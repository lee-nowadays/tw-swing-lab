"""出場規則用型態名稱對應：同一份設定下，回測結果要和改之前逐位相同。

tests/fixtures/backtest_baseline.json 是改之前（commit addecee）用同一段程式跑出來的：
每組的最後淨值、成交筆數和整份淨值曲線＋成交紀錄的 hash。拉回型態這輪改了定義、追高限制是新加的，
所以這裡不放拉回、並把追高限制關掉，只驗證「改成用名稱對應」本身沒有改變行為。
重新產生（只有在刻意改變行為時）：python tests/test_pattern_tags.py
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from synthetic import fake_universe  # noqa: E402

from twswing.analysis.panel import build_panel  # noqa: E402
from twswing.sim import engine as engine_mod  # noqa: E402
from twswing.sim.portfolios import Context, StrategyConfig, new_state, run_portfolio  # noqa: E402
from twswing.status import REMOVED_PATTERN_PARAMS  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "backtest_baseline.json"
# 兩種順序：清單順序不同時，同一天符合好幾種型態的股票取第一個，出場均線跟著不同
KEPT = {"a": ["breakout", "revenue", "institutional", "momentum"],
        "b": ["momentum", "institutional", "revenue", "breakout"]}
PIDS = ["core_satellite", "breakout", "revenue"]
# 第三輪把月營收、法人、動能從 config/strategy.json 拿掉了（程式還在）：這裡固定用拿掉之前設定檔裡的參數
REMOVED_PARAMS = {k: REMOVED_PATTERN_PARAMS[k] for k in ("momentum", "revenue", "institutional")}


def _digest(curve, trades) -> str:
    rows = [[repr(float(v)) for v in curve.to_numpy()],
            [[t.date, t.sid, t.side, t.shares, repr(t.price), None if t.pnl is None else repr(t.pnl), repr(t.fee)]
             for t in trades]]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def scenario() -> dict:
    prices, inst, rev, info = fake_universe(40, start="2016-01-01")
    panel = build_panel(prices, None, inst, rev, info)
    base = StrategyConfig.load(Path(__file__).resolve().parents[1] / "config" / "strategy.json")
    from twswing.analysis.patterns import PatternParams
    base = dataclasses.replace(base, patterns={**{k: PatternParams.from_dict(v) for k, v in REMOVED_PARAMS.items()},
                                               **base.patterns})
    out = {}
    for name, kept in KEPT.items():
        ctx = Context(panel, dataclasses.replace(base, kept=list(kept)))
        for pid in PIDS:
            for sm in ("close", "intraday"):
                curve, trades = run_portfolio(pid, ctx, new_state(pid, ctx), None, None, stop_mode=sm)
                out[f"{name}/{pid}/{sm}"] = {"final": repr(float(curve.iloc[-1])), "trades": len(trades),
                                             "sha": _digest(curve, trades)}
    return out


def _strategy(names, trails=None):
    from twswing.analysis.patterns import Features, PatternParams
    from twswing.sim.stock_strategy import StockStrategy
    from twswing.sim.engine import Book
    import pandas as pd
    prices, inst, rev, info = fake_universe(20, start="2023-01-01")
    panel = build_panel(prices, None, inst, rev, info)
    params = [PatternParams(n, trail_ma=(trails or {}).get(n, 20)) for n in names]
    book = Book(panel)
    return StockStrategy(book, Features(panel), params, pd.Series(1.0, index=panel.dates))


def test_exit_rule_found_by_name_not_list_position():
    from twswing.sim.engine import Position
    trails = {"breakout": 50, "revenue": 20, "momentum": 10}
    s1 = _strategy(["breakout", "revenue"], trails)
    s2 = _strategy(["momentum", "revenue"], trails)  # 換順序、拿掉 breakout
    pos = Position("1101", 1000, 50.0, "2024-01-02", 45.0, "revenue")
    assert s1.exit_params(pos) == (20, "revenue") and s2.exit_params(pos) == (20, "revenue")
    # 持倉自己存的出場均線優先（設定改了也照進場時的規則）
    pos = Position("1101", 1000, 50.0, "2024-01-02", 45.0, "breakout", trail_ma=50, max_stop=0.1)
    assert s2.exit_params(pos) == (50, "breakout")
    assert s2.below_trail(50).shape == s2.entry.shape  # 設定裡沒有的均線用到才算
    # 型態被拿掉、持倉也沒存：不會 IndexError，退回清單第一個
    pos = Position("1101", 1000, 50.0, "2024-01-02", 45.0, "breakout")
    assert s2.exit_params(pos) == (10, "momentum")


def test_old_tag_format_still_readable():
    from twswing.sim.engine import Position
    s = _strategy(["breakout", "revenue"], {"breakout": 50, "revenue": 20})
    old = lambda tag: Position("1101", 1000, 50.0, "2024-01-02", 45.0, tag)  # noqa: E731
    # 舊格式是改版前買的：照當時設定的出場均線，不看現在的設定或保留清單
    s3 = _strategy(["breakout"], {"breakout": 10})
    assert s3.exit_params(old("revenue:2")) == (20, "revenue")
    assert s3.exit_params(old("pullback:0")) == (20, "pullback")  # 現在拉回的最佳參數是 50 日，也不跟著變
    assert s3.exit_params(old("breakout:1")) == (50, "breakout")
    assert s.exit_params(old("revenue:0")) == (20, "revenue")
    assert s.exit_params(old("vcp:9")) == (50, "vcp")  # 位置超出也不會 IndexError
    assert s.exit_params(old("xyz:1")) == (20, "revenue")  # 不認得的名稱：照舊用清單位置
    assert s.exit_params(old("")) == (50, "breakout")
    # 舊狀態 JSON（沒有 trail_ma 欄位）讀得回來
    from twswing.sim.engine import State
    st = State.from_dict({"cash": 1.0, "positions": {"1101": {"sid": "1101", "shares": 1, "entry_price": 1.0,
                                                               "entry_date": "2024-01-02", "stop": None,
                                                               "tag": "revenue:1", "days": 3}}})
    assert st.positions["1101"].trail_ma is None and s.exit_params(st.positions["1101"]) == (20, "revenue")


def test_candidates_list_every_matching_pattern():
    import numpy as np
    s = _strategy(["breakout", "momentum", "revenue"])
    both = np.argwhere((s.match & (s.match - 1)) != 0)  # 同一天符合兩種以上
    assert len(both), "合成資料裡應該有同一天符合兩種型態的股票"
    i, j = both[0]
    reason = s.reason(i, j)
    assert reason.count("：") == len(s.matched(i, j)) >= 2
    assert s.params[int(s.tag[i, j])].pattern == s.params[s.matched(i, j)[0]].pattern  # 出場規則取第一個
    cand = dict((sid, r) for sid, _, r in s.candidates(i))
    assert cand[s.cols[j]] == reason
    det = {d["stock_id"]: d for d in s.candidate_details(i)}[s.cols[j]]
    assert det["reason"] == reason and det["pattern"] == det["patterns"][0] and len(det["patterns"]) >= 2
    assert [d["stock_id"] for d in s.candidate_details(i)] == [c[0] for c in s.candidates(i)]


def test_same_results_as_before(monkeypatch):
    monkeypatch.setattr(engine_mod, "MAX_GAP_UP", None, raising=False)
    want = json.loads(FIXTURE.read_text(encoding="utf-8"))
    got = scenario()
    assert got.keys() == want.keys()
    for k in want:
        assert got[k] == want[k], k


if __name__ == "__main__":
    engine_mod.MAX_GAP_UP = None
    FIXTURE.write_text(json.dumps(scenario(), indent=1) + "\n", encoding="utf-8")
    print("寫入", FIXTURE)


def test_skip_capped_drops_candidate_at_selection():
    import pandas as pd
    from twswing.sim.stock_strategy import StockStrategy
    base = _strategy(["breakout", "revenue"])
    assert base.capped.any(), "合成資料裡應該有停損被截到上限的候選"
    on = StockStrategy(base.book, base.features, base.params, pd.Series(1.0, index=base.book.panel.dates),
                       skip_capped=True)
    assert not (on.entry & on.capped).any()
    assert (on.entry == (base.entry & ~base.capped)).all()
