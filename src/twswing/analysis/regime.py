"""大盤燈號：先判斷大盤狀態，再決定個股可以投入幾成。

參考 tradermonty 的 market-breadth-analyzer、uptrend-analyzer、exposure-coach 與
HoMuChen/tw-market-breadth-skill 的做法，改用台股資料：

- 趨勢：加權指數相對長、中期均線
- 寬度：普通股收盤站上 200 日均線的比例（tw-market-breadth-skill 的主指標）
- 寬度動能：寬度的 8 日 EMA 是否高於 200 日 EMA
- 上升趨勢參與度：成交量夠大的股票中，收盤 > 50MA > 200MA 的比例

分數 0～100；綠燈可以買、黃燈小量、紅燈今天不要買。
只有加權指數資料時（例如只回測 ETF），分數只用趨勢一項。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from twswing.analysis.panel import Panel


@dataclass(frozen=True)
class RegimeParams:
    long_ma: int = 200
    mid_ma: int = 50
    green_at: float = 60
    red_below: float = 40
    min_liquidity: float = 50_000_000  # 上升趨勢參與度只看 20 日均成交值 ≥ 5,000 萬的股票

    def to_dict(self):
        return asdict(self)


def clip01(x):
    return np.clip(x, 0, 1)


def breadth(panel: Panel, ma: int = 200) -> pd.Series:
    stocks = panel.stocks()
    close = panel.close[stocks]
    avg = close.rolling(ma, min_periods=ma).mean()
    valid = avg.notna() & close.notna()
    above = (close > avg) & valid
    n = valid.sum(axis=1)
    return (above.sum(axis=1) / n.replace(0, np.nan) * 100).where(n >= 50)


def liquid_mask(panel: Panel, min_turnover: float, lookback: int = 20) -> pd.DataFrame:
    stocks = panel.stocks()
    avg = panel.turnover[stocks].rolling(lookback, min_periods=15).mean()
    return avg >= min_turnover


def uptrend_ratio(panel: Panel, min_turnover: float) -> pd.Series:
    stocks = panel.stocks()
    close = panel.close[stocks]
    ma50 = close.rolling(50, min_periods=50).mean()
    ma200 = close.rolling(200, min_periods=200).mean()
    liquid = liquid_mask(panel, min_turnover) & ma200.notna()
    up = (close > ma50) & (ma50 > ma200) & liquid
    n = liquid.sum(axis=1)
    return (up.sum(axis=1) / n.replace(0, np.nan) * 100).where(n >= 30)


def compute_regime(panel: Panel, params: RegimeParams = RegimeParams()) -> pd.DataFrame:
    """回傳每天的分數、各分項與燈號。只用當天收盤前（含）已知的資料。"""
    m = panel.market
    ma_long = m.rolling(params.long_ma, min_periods=params.long_ma).mean()
    ma_mid = m.rolling(params.mid_ma, min_periods=params.mid_ma).mean()
    trend = (
        50 * (m > ma_long)
        + 25 * (m > ma_mid)
        + 25 * (ma_mid > ma_mid.shift(10))
    ).where(ma_long.notna())

    out = pd.DataFrame({"taiex": m, "ma_long": ma_long, "ma_mid": ma_mid, "trend": trend})
    has_stocks = len(panel.stocks()) >= 50
    if has_stocks:
        b = breadth(panel, 200)
        ema8 = b.ewm(span=8, adjust=False).mean()
        ema200 = b.ewm(span=200, adjust=False).mean()
        up = uptrend_ratio(panel, params.min_liquidity)
        out["breadth"] = b
        out["breadth_score"] = clip01((b - 20) / 40) * 100
        out["breadth_momentum"] = 100.0 * (ema8 > ema200)
        out["uptrend"] = up
        out["uptrend_score"] = clip01((up - 10) / 35) * 100
        score = (
            0.35 * out["trend"]
            + 0.25 * out["breadth_score"]
            + 0.15 * out["breadth_momentum"]
            + 0.25 * out["uptrend_score"]
        )
        # 寬度資料還沒暖身完成的早期日子，先用趨勢一項
        out["score"] = score.fillna(out["trend"])
    else:
        out["score"] = out["trend"]

    out["light"] = np.select(
        [out["score"] >= params.green_at, out["score"] < params.red_below],
        ["green", "red"],
        "yellow",
    )
    out.loc[out["score"].isna(), "light"] = "red"
    out["stock_exposure"] = out["light"].map({"green": 1.0, "yellow": 0.5, "red": 0.0})
    return out


LIGHT_TEXT = {"green": "可以買", "yellow": "小量就好", "red": "今天不要買"}


def combine_with_etf(regime: pd.DataFrame, etf_on: pd.Series, params: RegimeParams = RegimeParams(),
                     core_weight: float = 0.7, stocks_follow_light: bool = True) -> pd.DataFrame:
    """把 ETF 新買點併進燈號，讓「今天」頁只有一個答案：

    - ETF 規則說不拿正二（加權轉弱）→ 紅燈，今天不要新買
    - ETF 規則拿正二、大盤分數 ≥ 綠燈門檻 → 綠燈，ETF 和個股都可以買
    - 其餘 → 黃燈，ETF 可以買、個股只用一半的格子（分數低於紅燈門檻時個股不買）
    建議投入成數 = 核心 ETF 七成 ×（拿正二與否）+ 個股三成 × 個股可用比例。
    """
    out = regime.copy()
    on = etf_on.reindex(out.index).fillna(False).astype(bool)
    score = out["score"]
    out["etf_on"] = on
    out["light"] = np.where(~on, "red", np.where(score >= params.green_at, "green", "yellow"))
    out["stock_exposure"] = np.where(
        ~on | score.isna() | (score < params.red_below), 0.0, np.where(score >= params.green_at, 1.0, 0.5)
    )
    if not stocks_follow_light:
        # 個股只看自己的型態條件，不管燈號：衛星三成隨時可用
        out["stock_exposure"] = 1.0
    out["exposure"] = core_weight * on + (1 - core_weight) * out["stock_exposure"]
    return out
