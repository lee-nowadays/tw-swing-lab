"""模擬帳戶存取（web/paper）：帳本欄位、同一個 transaction、重跑不重複、網站讀到的欄位。需要 sqlalchemy（CI 跑）。"""

import pandas as pd
import pytest
from sqlalchemy import select

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.sim import paper as sim
from twswing.sim.engine import State, Trade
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
    assert len(rows) == 4 and {r["updated_on"] for r in rows} == {days[-1]}  # 七成跟規則、三成 0050 已拿掉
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
