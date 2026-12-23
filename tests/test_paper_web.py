"""模擬帳戶存取（web/paper）：帳本欄位、同一個 transaction、重跑不重複、網站讀到的欄位。需要 sqlalchemy（CI 跑）。"""

import pandas as pd
import pytest
from sqlalchemy import select

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.sim import paper as sim
from twswing.sim.engine import FORWARD_FIXES, LEGACY_FIXES, State, Trade
from twswing.sim.portfolios import Context, StrategyConfig
from twswing.web import db, paper

DAYS = 30


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    prices, inst, rev, info = fake_universe(40, start="2023-06-01")
    ctx = Context(build_panel(prices, None, inst, rev, info), StrategyConfig.load())
    eng = db.get_engine(f"sqlite:///{tmp_path_factory.mktemp('paper') / 'web.sqlite'}")
    db.init_db(eng)
    recent = prices[prices["date"] >= ctx.book.dates[-DAYS - 5]]
    db.upsert(eng, db.prices, recent)
    db.upsert(eng, db.stocks, info.assign(market="twse", industry="半導體業")[["stock_id", "name", "market", "industry",
                                                                              "is_common"]])
    days = ctx.book.dates[-DAYS:]
    for d in days:
        paper.step(eng, ctx, d)
    return eng, ctx, days


def _trades(eng, pid=None):
    q = select(db.portfolio_trades)
    if pid:
        q = q.where(db.portfolio_trades.c.portfolio_id == pid)
    return db.read_df(eng, q)


def test_state_keeps_ledger_fields(setup):
    eng, ctx, days = setup
    rows = db.read_df(eng, select(db.portfolios)).to_dict("records")
    assert len(rows) == 5 and {r["updated_on"] for r in rows} == {days[-1]}  # 七成跟規則、三成 0050 已拿掉；12/23 加跌深收復
    for r in rows:
        st = paper._state(r)
        assert st["config_hash"] == sim.ledger_fingerprint(ctx)
        assert st["config_history"] == [{"from": days[0], "hash": sim.ledger_fingerprint(ctx),
                                          "parts": sim.ledger_parts(ctx)}]
        assert len(st["skipped"]) <= paper.SKIPPED_KEEP
        assert all({"date", "stock_id", "reason"} <= set(x) for x in st["skipped"])
    tr = _trades(eng)
    stock_buys = tr[(tr["side"] == "buy") & (tr["sleeve"] == "個股")]
    assert stock_buys["reason"].str.contains("訊號日 ").all()


def test_rerun_same_day_does_not_duplicate(setup):
    eng, ctx, days = setup
    before = len(_trades(eng))
    paper.step(eng, ctx, days[-1])
    assert len(_trades(eng)) == before
    # 強制重寫最後一段：先刪 since 之後的成交再寫，筆數不變
    row = db.read_df(eng, select(db.portfolios).where(db.portfolios.c.id == "paper1_half")).to_dict("records")[0]
    tr = _trades(eng, "paper1_half")
    last = tr[tr["date"] == days[-1]]
    again = [Trade(r.date, r.stock_id, r.side, int(r.shares), float(r.price), r.reason,
                   None if pd.isna(r.pnl) else float(r.pnl), float(r.fee), r.sleeve)
             for r in last.itertuples(index=False)]
    st = paper._state(row)
    plan = sim.plans()["half"]
    paper.save_account(eng, "paper1_half", plan, [State.from_dict(s) for s in st["sleeves"]], row["started_on"],
                       days[-1], pd.Series(dtype=float), again, st["capital"], st["round"],
                       extra={k: st[k] for k in ("skipped", "config_hash", "config_history")}, since=days[-2])
    assert len(_trades(eng, "paper1_half")) == len(tr)


def test_failed_write_does_not_move_updated_on(setup):
    eng, ctx, days = setup
    row = db.read_df(eng, select(db.portfolios).where(db.portfolios.c.id == "paper1_all")).to_dict("records")[0]
    n_eq = len(db.read_df(eng, select(db.portfolio_equity).where(db.portfolio_equity.c.portfolio_id == "paper1_all")))
    bad = [Trade("2099-01-02", "0050", "buy", 1, "not a number", "壞掉的成交")]  # 寫成交時出錯
    with pytest.raises(Exception):
        paper.save_account(eng, "paper1_all", sim.plans()["all"], [], row["started_on"], "2099-01-02",
                           pd.Series({"2099-01-02": 1.0}), bad, 1_000_000, 1, since=row["updated_on"])
    after = db.read_df(eng, select(db.portfolios).where(db.portfolios.c.id == "paper1_all")).to_dict("records")[0]
    assert after["updated_on"] == row["updated_on"] == days[-1]
    assert len(db.read_df(eng, select(db.portfolio_equity)
                          .where(db.portfolio_equity.c.portfolio_id == "paper1_all"))) == n_eq


def test_view_fields(setup):
    eng, ctx, days = setup
    v = paper.view(eng, ctx.cfg.core_weight)
    assert v["config"]["main"] == "half" and v["data_date"] == days[-1]
    acc = {a["id"]: a for a in v["accounts"]}
    assert acc[sim.BENCHMARK]["same_as"] is None
    for k, a in acc.items():
        assert "same_as" in a and a["same_as"] in (None, *acc) and a["same_as"] != k
        if a["same_as"]:
            assert acc[a["same_as"]]["same_as"] is None  # 指到的是代表帳戶
    for k, d in v["detail"].items():
        assert isinstance(d["skipped"], list) and d["config_hash"] == sim.ledger_fingerprint(ctx)
        assert [x["date"] for x in d["skipped"]] == sorted((x["date"] for x in d["skipped"]), reverse=True)


def test_ledger_state_keeps_last_30_and_tracks_config_changes():
    prev = {"skipped": [{"date": f"2026-01-{i:02d}", "stock_id": "1101", "reason": "開盤漲停，買不到", "sleeve": "個股"}
                        for i in range(1, 29)],
            "config_hash": "aaa", "config_history": [{"from": "2026-01-01", "hash": "aaa"}]}
    new = [{"date": "2026-02-02", "stock_id": "2330", "reason": "x", "sleeve": "個股", "kind": "buy_gap_up"},
           {"date": "2026-02-03", "stock_id": "2330", "reason": "y", "sleeve": "個股", "kind": "buy_gap_up"},
           {"date": "2026-02-04", "stock_id": "2330", "reason": "z", "sleeve": "個股", "kind": "buy_gap_up"}]
    out = paper.ledger_state(prev, new, "bbb", "2026-02-04")
    assert len(out["skipped"]) == 30 and out["skipped"][-1]["reason"] == "z" and "kind" not in out["skipped"][-1]
    assert out["config_hash"] == "bbb"
    assert out["config_history"] == [{"from": "2026-01-01", "hash": "aaa"}, {"from": "2026-02-04", "hash": "bbb"}]
    # 同一批再寫一次不會重複
    assert paper.ledger_state(out, new, "bbb", "2026-02-04") == out


def test_removed_plan_account_is_kept_but_skipped(setup):
    """拿掉的配法（七成跟規則、三成 0050）：資料庫裡的舊帳戶不刪，每天更新和網站略過；先顯示它的設定改回預設。"""
    eng, ctx, days = setup
    row = db.read_df(eng, select(db.portfolios).where(db.portfolios.c.id == "paper1_half")).to_dict("records")[0]
    db.upsert(eng, db.portfolios, [{**row, "id": "paper1_seventy", "name": "七成跟規則、三成 0050",
                                    "state": {**paper._state(row), "plan": "seventy"}, "updated_on": days[-2]}])
    db.set_kv(eng, paper.CONFIG_KEY, {**paper.get_config(eng), "main": "seventy"})
    assert paper.get_config(eng)["main"] == sim.DEFAULT_MAIN
    paper.step(eng, ctx, days[-1])  # 不會去動舊帳戶，也不會壞
    old = db.read_df(eng, select(db.portfolios).where(db.portfolios.c.id == "paper1_seventy")).to_dict("records")
    assert len(old) == 1 and old[0]["updated_on"] == days[-2]
    v = paper.view(eng, ctx.cfg.core_weight)
    assert v["config"]["main"] == sim.DEFAULT_MAIN and "seventy" not in {a["id"] for a in v["accounts"]}
    acc = {a["id"]: a for a in v["accounts"]}
    assert acc["stocks"]["experiment"]["until"] == "2027-06-18" and acc["stocks"]["reference_plans"] == ["seventy"]
    assert acc["half"]["experiment"] is None and acc["half"]["reference_plans"] == []


# ---------- 網站層的除權息（分析師第三次程式審查必改 1） ----------
# 57f7308 以前 step 的 since 一律等於 day，除權息查詢 date > day 且 ≤ day 每天都查不到：逐日跑、一次補跑都沒有 dividend。
# 這兩個測試在舊程式都會失敗。

ACOLS = ["stock_id", "date", "kind", "before_price", "after_price"]
DIV = 1.0  # 每股現金股利


@pytest.fixture(scope="module")
def div_setup():
    """最後 8 個交易日；0050 在第 5 天（days[4]）除息 1 元，參考價＝前一天收盤 − 1（corporate_actions 有這一筆）。
    ctx_for(d, fixes)：資料到 d 為止（含 d 以前的除權息）重建的 Context，跟 daily.compute_and_store 一樣。"""
    prices, inst, rev, info = fake_universe(40, start="2023-06-01")
    cfg = StrategyConfig.load()
    days = sorted(prices.loc[prices["stock_id"] == "TAIEX", "date"].unique())[-8:]
    before = float(prices.loc[(prices["stock_id"] == "0050") & (prices["date"] == days[3]), "close"].iloc[0])
    acts = pd.DataFrame([("0050", days[4], "dividend", before, before - DIV)], columns=ACOLS)
    panels = {}

    def ctx_for(d, fixes=FORWARD_FIXES):
        if d not in panels:
            panels[d] = build_panel(prices[prices["date"] <= d], acts[acts["date"] <= d], inst[inst["date"] <= d],
                                    rev[rev["date"] <= d], info)
        c = Context(panels[d], cfg, fixes)
        assert c.book.dates[-1] == d
        return c
    return acts, list(days), ctx_for


def _div_db(tmp_path, acts):
    eng = db.get_engine(f"sqlite:///{tmp_path / 'web.sqlite'}")
    db.init_db(eng)
    db.upsert(eng, db.corporate_actions, acts)
    return eng


def _dividends(eng, pid):
    tr = _trades(eng, pid)
    return tr, tr[tr["side"] == "dividend"]


def test_dividend_booked_when_stepping_day_by_day(div_setup, tmp_path):
    # (a) 每天收盤後跑一天（網站平常的做法）：除息那天要有 dividend 成交，股數＝持股、金額＝持股 × 1 元
    acts, days, ctx_for = div_setup
    eng = _div_db(tmp_path, acts)
    for d in days:
        paper.step(eng, ctx_for(d), d)
    tr, div = _dividends(eng, f"paper1_{sim.BENCHMARK}")
    held = int(tr.loc[tr["side"] == "buy", "shares"].sum())
    assert held > 0 and list(div["date"]) == [days[4]]
    assert int(div["shares"].iloc[0]) == held and div["pnl"].iloc[0] == pytest.approx(held * DIV, abs=1)
    _, div_half = _dividends(eng, "paper1_half")  # 一半一直拿 0050 的那份也有
    assert days[4] in set(div_half["date"])


def test_dividend_booked_on_catch_up_and_switch_day_is_first_catch_up_day(div_setup, tmp_path):
    # (b) 前兩天用修正前的引擎逐日跑；之後 updated_on 停在 days[1]（例如資料不完整被擋住幾天），
    # 再用修正後的引擎、ctx_for 一次補到最後一天：補跑期間的除息要入帳，帳本指紋換了、from 記補跑的第一天 days[2]
    acts, days, ctx_for = div_setup
    eng = _div_db(tmp_path, acts)
    for d in days[:2]:
        paper.step(eng, ctx_for(d, LEGACY_FIXES), d)
    rows = db.read_df(eng, select(db.portfolios)).to_dict("records")
    assert {r["updated_on"] for r in rows} == {days[1]}
    last = days[-1]
    paper.step(eng, ctx_for(last), last, ctx_for=ctx_for)
    rows = db.read_df(eng, select(db.portfolios)).to_dict("records")
    assert len(rows) == 5 and {r["updated_on"] for r in rows} == {last}
    old_fp, new_fp = sim.ledger_fingerprint(ctx_for(days[1], LEGACY_FIXES)), sim.ledger_fingerprint(ctx_for(last))
    assert old_fp != new_fp
    for r in rows:
        st = paper._state(r)
        assert [(h["from"], h["hash"]) for h in st["config_history"]] == [(days[0], old_fp), (days[2], new_fp)]
        assert st["config_hash"] == new_fp
    tr, div = _dividends(eng, f"paper1_{sim.BENCHMARK}")
    held = int(tr.loc[tr["side"] == "buy", "shares"].sum())
    assert held > 0 and list(div["date"]) == [days[4]]
    assert int(div["shares"].iloc[0]) == held and div["pnl"].iloc[0] == pytest.approx(held * DIV, abs=1)
    eq = db.read_df(eng, select(db.portfolio_equity).where(db.portfolio_equity.c.portfolio_id == f"paper1_{sim.BENCHMARK}"))
    assert set(days[2:]) <= set(eq["date"])  # 補跑的每一天都有淨值（逐日重建）


def test_past_start_on_backfills_across_dividend_without_catch_up_error(div_setup, tmp_path, monkeypatch):
    # 12/23：開新一輪選了過去的開始日，中間有除權息 → 以前會 CatchUpError、整個模擬帳戶沒更新。
    # 現在開始日～今天用今天的還原價一次補算（不另外處理除權息），記下補算期間；隔天起照常逐日跑、照常入帳股利。
    acts, days, ctx_for = div_setup
    eng = _div_db(tmp_path, acts)
    monkeypatch.setattr(paper, "EARLIEST_START", "2000-01-01")  # 合成資料的日子比正式的最早開始日還早
    paper.set_config(eng, capital=1_000_000, start_on=days[1], today=days[-1])
    paper.step(eng, ctx_for(days[6]), days[6], ctx_for=ctx_for)
    rows = db.read_df(eng, select(db.portfolios)).to_dict("records")
    assert len(rows) == 5 and {r["started_on"] for r in rows} == {days[1]} and {r["updated_on"] for r in rows} == {days[6]}
    for r in rows:
        assert paper._state(r)["backfill"] == {"from": days[1], "to": days[6]}
    rnd = int(paper.get_config(eng)["round"])
    tr, div = _dividends(eng, paper.account_id(rnd, sim.BENCHMARK))
    assert int(tr.loc[tr["side"] == "buy", "shares"].sum()) > 0 and div.empty  # 股利已在還原價裡
    paper.step(eng, ctx_for(days[7]), days[7], ctx_for=ctx_for)
    rows = db.read_df(eng, select(db.portfolios)).to_dict("records")
    assert {r["updated_on"] for r in rows} == {days[7]}
    assert all(paper._state(r)["backfill"] == {"from": days[1], "to": days[6]} for r in rows)
