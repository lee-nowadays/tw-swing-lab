"""第六輪：R 的 import 閉包探針（spec-v3 2.3、A-review3 6.2 C）＋合成美股資料。

`forward_replay.import_closure("scripts/r6_closure_probe.py:probe")` 在乾淨的 Python 裡跑 probe()：
三個實驗路徑各跑一次 R 包裝（台股 breakout、core_satellite、etf＋基準 0050；美股 qld_vol＋基準 QQQ；
另加實際下單 qqq_200ma，同一支美股重放器），
收集這時 sys.modules 裡的 twswing.* 檔案＝r_lock 的檔案清單（聯集）。

這支程式只 import twswing.forward_replay（R 包裝）和它自己的依賴；不准 import twswing.forward（判定程式）、
twswing.web.*，否則閉包就不對了。本身在 scripts/，不是 twswing 模組，不會被收進閉包。

台股：本機 data/market/prices.csv（只到 2026-12-16；只有 TAIEX、0050、00631L）＋合成個股（本機沒有個股資料）。
美股：本機 us_prices.csv 沒有 QQQ／QLD，用合成 QQQ、QLD、DTB3、DEXTAUS。
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from twswing import forward_replay as fr  # noqa: E402
from twswing.sim.engine import R5_FIXES  # noqa: E402
from twswing.sim.paper import PAPER_COSTS  # noqa: E402

LOCAL_THROUGH = "2026-12-16"  # 本機台股資料最後一天（T0＝12-18 之前）
TW_SNAPSHOT_KEYS = list(fr.SNAPSHOT_FIELDS) + ["removed_patterns_t0"]
QLD_SNAPSHOT = {"asset": "QLD", "signal_asset": "QQQ", "rule": "vol_target", "leverage": 2, "TARGET_VOL": 0.30,
                "BAND": 0.01, "steps": [0.0, 0.25, 0.5, 0.75, 1.0], "signal_window_days": 760,
                "signal_source": "src/twswing/web/us_daily.py vol_target／band_trend（forward_replay 逐字抄、測試核對 AST）"}
QQQ200_SNAPSHOT = {"asset": "QQQ", "signal_asset": "QQQ", "rule": "band_trend", "n": 200, "BAND": 0.01,
                   "signal_window_days": 760,
                   "signal_source": "src/twswing/web/us_daily.py band_trend（forward_replay 逐字抄、測試核對 AST）"}
US_COSTS = {"commission_rate": 0.0025, "min_commission_usd": 15.0, "slippage": 0.0005, "fx": 0.001,
            "dividend_withholding": 0.3, "cash_interest_share": 0.7}
# 只報告的兩組成本（A-codereview2 判斷點：登記時就寫死，報告用哪組不是事後選）
US_COSTS_REPORT = {
    "e4": {"commission_rate": 0.002, "min_commission_usd": 0.0, "slippage": 0.0, "fx": 0.001,
           "dividend_withholding": 0.3, "cash_interest_share": 0.7},
    "site": {"commission_rate": 0.0005, "min_commission_usd": 0.0, "slippage": 0.0, "fx": 0.001,
             "dividend_withholding": 0.3, "cash_interest_share": 0.7},
    "note": "e4＝E4 美股每邊 0.2%（全放手續費率、無最低、不另加滑價）；site＝U1 costs.site（網站 us_backtest 口徑）；"
            "兩組都只報告，判定用 costs（U1 base）",
}
RF_MAX_GAP = 5  # U1 data.rf_fallback.max_gap_trading_days
TW_WINDOW_DAYS = 600  # 和網站 web/daily.py WINDOW_DAYS 一樣
US_SIGNAL_WINDOW_DAYS = 760  # 和網站美股資料庫留的天數 KEEP_DAYS 一樣


# ================================================================ 登記檔裡重放要用的部分（登記腳本也用這裡）


def tw_snapshot_entry(values: dict) -> dict:
    return {"values": values, "lock_keys": TW_SNAPSHOT_KEYS, "sha256": fr.snapshot_sha(values, TW_SNAPSHOT_KEYS)}


def us_snapshot_entry(values: dict) -> dict:
    values = dict(values)
    keys = sorted(values)
    return {"values": values, "lock_keys": keys, "sha256": fr.snapshot_sha(values, keys)}


def replay_parts(tw_values: dict, t0_tw: str, t0_us: str, capital_twd: float = 1_000_000) -> dict:
    """登記檔裡 R 重放讀的欄位：experiments 的 t0、本金、成本、引擎修正、整股；config_snapshot。"""
    tw = {"t0": t0_tw, "capital_twd": capital_twd, "costs": asdict(PAPER_COSTS), "engine_fixes": asdict(R5_FIXES)}
    us = {"t0": t0_us, "capital_twd": capital_twd, "costs": dict(US_COSTS), "units": "whole",
          "rf_max_gap_trading_days": RF_MAX_GAP, "costs_report_only": json.loads(json.dumps(US_COSTS_REPORT))}
    return {
        "experiments": {
            "breakout": dict(tw), "core_satellite": dict(tw), "etf": dict(tw),
            "qld_vol": json.loads(json.dumps(us)), "qqq_200ma": json.loads(json.dumps(us)),
        },
        "replay": {"tw_window_days": TW_WINDOW_DAYS, "us_signal_window_days": US_SIGNAL_WINDOW_DAYS},
        "config_snapshot": {"breakout": tw_snapshot_entry(tw_values), "core_satellite": tw_snapshot_entry(tw_values),
                            "etf": tw_snapshot_entry(tw_values), "qld_vol": us_snapshot_entry(QLD_SNAPSHOT),
                            "qqq_200ma": us_snapshot_entry(QQQ200_SNAPSHOT)},
    }


# ================================================================ 合成資料


def fake_tw_stocks(dates: list[str], n: int = 40, seed: int = 7) -> tuple[pd.DataFrame, pd.DataFrame]:
    """合成台股個股日K（和 tests/synthetic.fake_stocks 同一種做法）＋stocks 表（普通股）。"""
    rng = np.random.default_rng(seed)
    rows, T = [], len(dates)
    for k in range(n):
        sid = str(2101 + k * 7)
        drift, vol = rng.normal(0.0006, 0.0008), rng.uniform(0.012, 0.03)
        r = rng.normal(drift, vol, T)
        for _ in range(4):
            s = rng.integers(0, max(1, T - 120))
            r[s:s + 80] += rng.normal(0.002, 0.002)
        close = 50 * np.exp(np.cumsum(r))
        op = close * np.exp(rng.normal(0, vol / 3, T))
        hi = np.maximum(op, close) * (1 + np.abs(rng.normal(0, vol / 2, T)))
        lo = np.minimum(op, close) * (1 - np.abs(rng.normal(0, vol / 2, T)))
        volume = rng.lognormal(14.5, 0.5, T) * (1 + 2 * (r > 2 * vol))
        rows.append(pd.DataFrame({"stock_id": sid, "date": dates, "open": op.round(2), "high": hi.round(2),
                                  "low": lo.round(2), "close": close.round(2), "volume": volume.astype(int),
                                  "turnover": (volume * close).astype(int)}))
    px = pd.concat(rows, ignore_index=True)
    ids = sorted(px["stock_id"].unique())
    return px, pd.DataFrame({"stock_id": ids, "name": [f"合成{s}" for s in ids], "is_common": True})


def synthetic_us(start: str = "2023-01-03", end: str = "2026-12-31", seed: int = 11):
    """合成美股：QQQ（季配息）、QLD（2 倍日報酬減耗損、少量配息）、DTB3（年化 %，偶有缺值）、DEXTAUS（台幣／美元）。
    格式：us_prices 長表（stock_id、date、open、high、low、close、adj_close、dividend），利率、匯率是日期字串 index 的 Series。"""
    rng = np.random.default_rng(seed)
    cal = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, end)]
    cal = [d for d in cal if d[5:] not in ("01-01", "07-04", "12-25")]
    T = len(cal)
    regime = np.where((np.arange(T) // 160) % 3 == 2, -0.0012, 0.0009)  # 偶爾一段下跌，讓 200 日線訊號有進有出
    vol = np.where((np.arange(T) // 90) % 2 == 0, 0.009, 0.019)
    rq = rng.normal(regime, vol)
    q_close = 300 * np.exp(np.cumsum(rq))
    q_open = np.r_[q_close[0], q_close[:-1]] * np.exp(rng.normal(0, 0.004, T))
    rl = 2 * rq - 0.00004 + rng.normal(0, 0.0008, T)
    l_close = 60 * np.exp(np.cumsum(rl))
    l_open = np.r_[l_close[0], l_close[:-1]] * np.exp(2 * np.log(q_open / np.r_[q_close[0], q_close[:-1]]))
    out = []
    for sid, op, cl, every, yld in (("QQQ", q_open, q_close, 63, 0.0015), ("QLD", l_open, l_close, 126, 0.0005)):
        div = np.zeros(T)
        ex = np.arange(40, T, every)
        div[ex] = np.round(cl[ex - 1] * yld, 4)
        adj = np.ones(T)
        f = 1.0
        for i in range(T - 1, -1, -1):
            adj[i] = f
            if div[i] > 0:
                f *= 1 - div[i] / cl[i - 1]
        hi = np.maximum(op, cl) * 1.003
        lo = np.minimum(op, cl) * 0.997
        out.append(pd.DataFrame({"stock_id": sid, "date": cal, "open": op.round(4), "high": hi.round(4),
                                 "low": lo.round(4), "close": cl.round(4), "adj_close": (cl * adj).round(4),
                                 "dividend": div}))
    px = pd.concat(out, ignore_index=True)
    rf = pd.Series(4.5 + np.cumsum(rng.normal(0, 0.01, T)), index=cal).round(2)
    rf.iloc[rng.choice(T, size=max(1, T // 50), replace=False)] = np.nan  # FRED 的「.」缺值
    fx = pd.Series(31.5 + np.cumsum(rng.normal(0, 0.03, T)), index=cal).round(4)
    return px, rf, fx, cal


# ================================================================ 探針


def local_tw(through: str = LOCAL_THROUGH, n_stocks: int = 40):
    """本機台股（≤ through）＋合成個股；除權息表。"""
    px = pd.read_csv(ROOT / "data" / "market" / "prices.csv", dtype={"stock_id": str})
    px = px[px["date"] <= through]
    acts = pd.read_csv(ROOT / "data" / "market" / "corporate_actions.csv", dtype={"stock_id": str})
    acts = acts[acts["date"] <= through]
    dates = sorted(px.loc[px["stock_id"] == "TAIEX", "date"])
    st_px, stocks = fake_tw_stocks(dates, n_stocks)
    return pd.concat([px, st_px], ignore_index=True), acts, stocks, dates


def probe(n_days: str = "6") -> None:
    """三個實驗路徑（台股三個實驗＋0050 基準、美股 QLD＋QQQ 基準）各跑一次 R。"""
    from twswing.sim.portfolios import StrategyConfig
    from twswing.status import REMOVED_PATTERNS

    n = int(n_days)
    prices, acts, stocks, dates = local_tw()
    cfg = StrategyConfig.load(ROOT / "config" / "strategy.json")
    values = fr.snapshot_from_config(cfg, REMOVED_PATTERNS)
    days = dates[-n:]
    us_px, rf, fx, cal = synthetic_us(end="2026-06-30")
    us_days = cal[-n:]
    reg = replay_parts(values, days[0], us_days[0])

    out = fr.run_replay(reg, tw_data=fr.TwData(prices, acts, LOCAL_THROUGH, stocks=stocks), tw_days=days,
                        us_data_for=fr.us_data_for(fr.us_frames(us_px), us_days[-1]), us_days=us_days, rf_y=rf, fx=fx,
                        us_exp_ids=("qld_vol", "qqq_200ma"))
    want = {"breakout", "core_satellite", "etf", "bench:0050", "qld_vol", "qqq_200ma", "bench:QQQ"}
    if set(out) != want:
        raise RuntimeError(f"探針沒跑到全部路徑：{sorted(out)}")


if __name__ == "__main__":
    probe(*sys.argv[1:])
