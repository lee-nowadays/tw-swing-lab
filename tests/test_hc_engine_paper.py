"""模擬帳戶選過去的開始日：補算要用得到 200 日線的歷史、最早能選的日子跟著資料庫走、還沒到開始日不先開帳戶。
行情都是編的（加權一路往上），資料庫照正式的只留 760 天。"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from synthetic import fake_stocks
from twswing.analysis.panel import build_panel
from twswing.sim import paper as sim
from twswing.sim.engine import FORWARD_FIXES
from twswing.sim.portfolios import Context, StrategyConfig
from twswing.web import daily, db, paper

END = "2026-12-16"
START = "2025-10-01"  # 比 600 天的訊號視窗湊滿 200 日線的那天早
DAYS = pd.bdate_range("2023-06-01", END).strftime("%Y-%m-%d").tolist()


def _etf(sid, base, beta):
    r = 0.0011 + np.random.default_rng(3).normal(0, 0.006, len(DAYS))
    close = base * np.cumprod(1 + beta * r)
    op = np.r_[base, close[:-1]] * (1 + beta * r * 0.3)
    return pd.DataFrame({"stock_id": sid, "date": DAYS, "open": op.round(2), "high": (np.maximum(op, close) * 1.002).round(2),
                         "low": (np.minimum(op, close) * 0.998).round(2), "close": close.round(2), "volume": 10 ** 7,
                         "turnover": 10 ** 9})


@pytest.fixture(scope="module")
def prices():
    return pd.concat([_etf("TAIEX", 15000.0, 1), _etf("0050", 45.0, 1), _etf("00631L", 9.0, 2), fake_stocks(DAYS, 12)],
                     ignore_index=True)


@pytest.fixture(scope="module")
def stocks(prices):
    ids = sorted(set(prices["stock_id"]) - {"TAIEX"})
    return pd.DataFrame({"stock_id": ids, "name": [f"測試{s}" for s in ids], "market": "twse", "industry": "半導體業",
                         "is_common": [not s.startswith("00") for s in ids]})


def _db(tmp_path, prices, stocks, since):
    eng = db.get_engine(f"sqlite:///{tmp_path / 'web.sqlite'}")
    db.init_db(eng)
    db.upsert(eng, db.prices, prices[prices["date"] >= since])
    db.upsert(eng, db.stocks, stocks)
    return eng


def _kept(day=END):
    return (date.fromisoformat(day) - timedelta(days=daily.KEEP_DAYS)).isoformat()


def _rows(eng):
    return {paper._state(r)["plan"]: r for r in db.read_df(eng, select(db.portfolios)).to_dict("records")
            if paper.is_paper(r["id"])}


def test_past_start_uses_enough_history_for_the_200_day_line(tmp_path, prices, stocks):
    eng = _db(tmp_path, prices, stocks, _kept())
    paper.set_config(eng, capital=1_000_000, start_on=START, today=END)
    errors = []
    daily.compute_and_store(eng, END, errors=errors)
    assert errors == []
    rows = _rows(eng)
    assert {r["started_on"] for r in rows.values()} == {START}
    tr = db.read_df(eng, select(db.portfolio_trades).order_by(db.portfolio_trades.c.id))
    first = tr[tr["portfolio_id"] == rows["all"]["id"]].iloc[0]
    assert (first["date"], first["side"], first["stock_id"]) == ("2025-10-02", "buy", "00631L")
    assert "在 200 日線" in first["reason"] and "之上" in first["reason"]
    picks = tr[(tr["portfolio_id"] == rows["stocks"]["id"]) & (tr["sleeve"] == "個股") & (tr["side"] == "buy")]
    assert len(picks) and picks["date"].min() < "2025-12-31"  # 個股那份也要用 200 日線，以前這段一檔都不買
    # 跟完整歷史一次算的結果一樣
    full = Context(build_panel(prices, None, None, None, stocks), StrategyConfig.load(), FORWARD_FIXES)
    eq = db.read_df(eng, select(db.portfolio_equity).where(db.portfolio_equity.c.date == END))
    got = dict(zip(eq["portfolio_id"], eq["equity"]))
    for plan in sim.plans(full.cfg.core_weight).values():
        curve, trades = sim.run_account(plan, full, sim.new_states(plan, 1_000_000), start=START, end=END)
        assert got[rows[plan.id]["id"]] == pytest.approx(curve.iloc[-1], abs=0.01), plan.id
        assert (tr["portfolio_id"] == rows[plan.id]["id"]).sum() == len(trades)


def test_daily_signals_keep_their_own_window(tmp_path, prices, stocks, monkeypatch):
    # 多讀的歷史只給補算用：不用補算的日子不讀第二次，訊號的視窗照舊
    eng = _db(tmp_path, prices, stocks, _kept())
    spans, real = [], daily.load_panel

    def spy(*a, **k):
        p = real(*a, **k)
        spans.append(str(p.dates[0]))
        return p
    monkeypatch.setattr(daily, "load_panel", spy)
    signal_from = (date.fromisoformat(END) - timedelta(days=daily.WINDOW_DAYS)).isoformat()
    daily.compute_and_store(eng, END)  # 沒選開始日
    assert len(spans) == 1 and spans[0] >= signal_from
    paper.set_config(eng, capital=1_000_000, start_on=START, today=END)
    daily.compute_and_store(eng, END)
    assert len(spans) == 3 and spans[1] >= signal_from > spans[2]
    daily.compute_and_store(eng, END)  # 補算完了：不再讀
    assert len(spans) == 4 and spans[3] >= signal_from


def test_earliest_start_follows_the_oldest_day_in_the_database(tmp_path, prices, stocks):
    # 資料庫只留 760 天，最舊的日子每天往前移；第 200 個交易日比固定的那天晚，就用第 200 個交易日
    oldest = "2025-03-03"
    eng = _db(tmp_path, prices, stocks, oldest)
    want = DAYS[DAYS.index(oldest) + 199]
    assert want > paper.EARLIEST_START
    assert paper.view(eng)["config"]["earliest_start"] == want
    with pytest.raises(ValueError, match=want):
        paper.set_config(eng, capital=1_000_000, start_on="2025-10-01", today=END)
    assert paper.set_config(eng, capital=1_000_000, start_on=want, today=END)["start_on"] == want
    # 選好以後資料又往前移了幾天：從算得出 200 日線的第一天開始，不用空的均線硬算
    db.set_kv(eng, paper.CONFIG_KEY, {**paper.get_config(eng), "start_on": "2025-10-01"})
    daily.compute_and_store(eng, END)
    rows = _rows(eng)
    assert len(rows) == 5 and {r["started_on"] for r in rows.values()} == {want}


def test_earliest_start_is_the_fixed_day_when_history_is_long_or_missing(tmp_path, prices, stocks):
    eng = _db(tmp_path, prices, stocks, _kept())
    assert paper.view(eng)["config"]["earliest_start"] == paper.EARLIEST_START
    with db.get_engine(f"sqlite:///{tmp_path / 'web.sqlite'}").begin() as conn:
        conn.execute(db.prices.delete().where(db.prices.c.date < DAYS[-50]))
    assert paper.view(eng)["config"]["earliest_start"] == paper.EARLIEST_START


def test_accounts_do_not_open_before_the_chosen_day(tmp_path, prices, stocks):
    # 網站落後幾天時選了開始日：補跑前面那幾天先不開帳戶，到選的那天才開
    eng = _db(tmp_path, prices, stocks, _kept())
    before, chosen, after = DAYS[-6], DAYS[-4], DAYS[-3]
    paper.set_config(eng, capital=1_000_000, start_on=chosen, today=after)
    daily.compute_and_store(eng, before)
    assert _rows(eng) == {} and db.get_kv(eng, "paper_error") is None
    daily.compute_and_store(eng, chosen)
    assert len(_rows(eng)) == 5 and {r["started_on"] for r in _rows(eng).values()} == {chosen}
    daily.compute_and_store(eng, after)
    assert {(r["started_on"], r["updated_on"]) for r in _rows(eng).values()} == {(chosen, after)}
