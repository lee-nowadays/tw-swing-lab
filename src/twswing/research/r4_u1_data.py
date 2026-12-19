"""第四輪 R4-U1 的資料：下載（只在 CI 跑）、存檔、讀檔、資料檢查（規格 v5 第 2.1、2.2 節）。

    PYTHONPATH=src python3 -m twswing.research.r4_u1_data --out-dir data/research   # CI：下載並存三個 CSV

下載用 yfinance（固定版本，版本不符登記 → 中止）和 FRED 的 CSV（DEXTAUS、DTB3），外加 ^IRX 給 DTB3 逐日補缺。
存檔：r4_u1_prices.csv、r4_u1_fx.csv、r4_u1_rf.csv，另寫 r4_u1_data_meta.json（sha256、版本、每檔第一天）。
只放研究分支／artifact，不寫正式資料庫。本機沒有 yfinance、連不到 Yahoo，所以下載函式只在測試裡用假物件驗。
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PRICE_COLS = ["stock_id", "date", "open", "high", "low", "close", "adj_close", "volume", "dividend", "split",
              "capital_gain"]
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"


class DataAbort(RuntimeError):
    """資料檢查不過：中止並列出（規格寫「中止」的地方）。"""


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def date_str(index) -> list[str]:
    """index.date 的 %Y-%m-%d，不做時區換算（tz-aware 和 naive 一樣處理）。"""
    idx = pd.DatetimeIndex(index)
    return [d.strftime("%Y-%m-%d") for d in idx.date]


# ---------------------------------------------------------------- 下載（CI）

def check_yf_version(yf_module, want: str) -> str:
    have = getattr(yf_module, "__version__", None)
    if have != want:
        raise DataAbort(f"yfinance 版本 {have} 跟登記的 {want} 不同（規格 2.2：不符 → 中止）")
    return have


def fetch_prices(tickers: list[str], start: str, want_version: str, yf_module=None) -> pd.DataFrame:
    """yf.download(..., auto_adjust=False, actions=True, group_by="ticker", threads=False) → PRICE_COLS 的長表。
    yf_module 只給測試換成假物件。沒有 Dividends／Stock Splits／Capital Gains 欄位的標的補 0。"""
    if yf_module is None:
        import yfinance as yf_module  # noqa: PLC0415  （只在 CI 安裝）
    check_yf_version(yf_module, want_version)
    raw = yf_module.download(tickers, start=start, auto_adjust=False, actions=True, group_by="ticker",
                             threads=False, progress=False)
    out = []
    for t in tickers:
        if isinstance(raw.columns, pd.MultiIndex):
            if t not in raw.columns.get_level_values(0):
                raise DataAbort(f"{t} 沒有下載到資料")
            df = raw[t]
        else:
            df = raw
        df = df.dropna(subset=["Close"])
        if df.empty:
            raise DataAbort(f"{t} 沒有下載到資料")

        def col(name: str) -> np.ndarray:
            return df[name].fillna(0).to_numpy(float) if name in df.columns else np.zeros(len(df))

        out.append(pd.DataFrame({
            "stock_id": t, "date": date_str(df.index),
            "open": df["Open"].to_numpy(float), "high": df["High"].to_numpy(float),
            "low": df["Low"].to_numpy(float), "close": df["Close"].to_numpy(float),
            "adj_close": df["Adj Close"].to_numpy(float), "volume": col("Volume"),
            "dividend": col("Dividends"), "split": col("Stock Splits"), "capital_gain": col("Capital Gains"),
        }))
    return pd.concat(out, ignore_index=True)[PRICE_COLS]


def fetch_irx(start: str, want_version: str, yf_module=None) -> pd.DataFrame:
    if yf_module is None:
        import yfinance as yf_module  # noqa: PLC0415
    check_yf_version(yf_module, want_version)
    raw = yf_module.download(["^IRX"], start=start, auto_adjust=False, actions=False, group_by="ticker",
                             threads=False, progress=False)
    df = raw["^IRX"] if isinstance(raw.columns, pd.MultiIndex) else raw
    df = df.dropna(subset=["Close"])
    return pd.DataFrame({"date": date_str(df.index), "irx": df["Close"].to_numpy(float)})


def fetch_fred(series: str, getter=None) -> pd.DataFrame:
    """FRED 的 CSV：第一欄日期、第二欄數值（缺值是 '.'）。getter(url) → 文字，只給測試換。"""
    if getter is None:
        import requests  # noqa: PLC0415

        def getter(url: str) -> str:
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            return r.text
    df = pd.read_csv(io.StringIO(getter(FRED_URL.format(series=series))))
    df.columns = ["date", series]
    df[series] = pd.to_numeric(df[series], errors="coerce")
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    return df


def download_all(reg: dict, out_dir: str | Path, yf_module=None, getter=None) -> dict:
    """CI：下載價格、匯率、無風險利率，存 CSV，回傳 meta（sha256、版本、每檔第一天）。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    u = reg["universe"]
    tickers = list(dict.fromkeys(u["risk_assets"] + [u["parking_asset"]] + u["benchmark_only"]
                                 + u["efa_variant"]["risk_assets"] + u["report_only"]))
    start = reg["data"]["download_start"]
    ver = reg["data"]["yfinance_version"]
    prices = fetch_prices(tickers, start, ver, yf_module)
    fred = reg["data"]["fred"]
    fx = fetch_fred(fred["fx"], getter).rename(columns={fred["fx"]: "usdtwd"})
    rf = fetch_fred(fred["rf"], getter).rename(columns={fred["rf"]: "dtb3"})
    irx = fetch_irx(start, ver, yf_module)
    rf = rf.merge(irx, on="date", how="outer").sort_values("date").reset_index(drop=True)
    files = reg["data"]["files"]
    paths = {k: out_dir / Path(v).name for k, v in files.items()}
    prices.to_csv(paths["prices"], index=False)
    fx.to_csv(paths["fx"], index=False)
    rf.to_csv(paths["rf"], index=False)
    if yf_module is None:
        import yfinance as yf_module  # noqa: PLC0415
    meta = {"files": {k: {"path": str(p), "sha256": sha256_file(p)} for k, p in paths.items()},
            "yfinance_version": getattr(yf_module, "__version__", None), "pandas_version": pd.__version__,
            "first_dates": prices.groupby("stock_id")["date"].min().to_dict()}
    (out_dir / "r4_u1_data_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n",
                                                  encoding="utf-8")
    return meta


# ---------------------------------------------------------------- 讀檔

def load_prices(path: str | Path) -> dict[str, pd.DataFrame]:
    df = pd.read_csv(path, dtype={"stock_id": str, "date": str})
    missing = [c for c in PRICE_COLS if c not in df.columns]
    if missing:
        raise DataAbort(f"{path} 少欄位 {missing}")
    return prices_from_long(df)


def prices_from_long(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    out = {}
    for t, g in df.groupby("stock_id", sort=False):
        g = g.sort_values("date").set_index("date")
        out[t] = g[[c for c in PRICE_COLS if c not in ("stock_id", "date")]].astype(float)
    return out


def load_series(path: str | Path, col: str) -> pd.Series:
    df = pd.read_csv(path, dtype={"date": str})
    s = pd.to_numeric(df[col], errors="coerce")
    s.index = df["date"]
    return s.dropna().sort_index()


# ---------------------------------------------------------------- 資料檢查（規格 2.2）

def check_calendar(px: dict[str, pd.DataFrame], tickers: list[str], abort: bool = True) -> dict:
    """SPY 的日子＝交易日。其他標的上市後在 SPY 有開的日子缺 → 中止；某標的有、SPY 沒有 → 中止。"""
    spy = set(px["SPY"].index)
    problems = {}
    for t in tickers:
        if t == "SPY" or t not in px:
            continue
        have = set(px[t].index)
        first = min(have)
        miss = sorted(d for d in spy if d >= first and d not in have)
        extra = sorted(have - spy)
        if miss or extra:
            problems[t] = {"missing": miss[:50], "n_missing": len(miss), "extra": extra[:50], "n_extra": len(extra)}
    if problems and abort:
        raise DataAbort(f"交易日曆不一致（SPY 為準）：{problems}")
    return problems


def check_splits(px: dict[str, pd.DataFrame], since: str = "2004-01-01") -> None:
    bad = {t: df.index[(df.index >= since) & ~df["split"].isin([0.0, 1.0])].tolist() for t, df in px.items()}
    bad = {t: v for t, v in bad.items() if v}
    if bad:
        raise DataAbort(f"{since} 之後有分割（split 不是 0 或 1）：{bad}")


def check_capital_gains(px: dict[str, pd.DataFrame]) -> None:
    bad = {t: df.index[df["capital_gain"].fillna(0) != 0].tolist() for t, df in px.items()}
    bad = {t: v for t, v in bad.items() if v}
    if bad:
        raise DataAbort(f"Capital Gains 有非 0（不默默併入股利）：{bad}")


def check_duplicate_dividends(long_df: pd.DataFrame) -> None:
    d = long_df[long_df["dividend"].fillna(0) != 0]
    dup = d[d.duplicated(["stock_id", "date"], keep=False)]
    if not dup.empty:
        raise DataAbort(f"同一標的同一除息日重複出現：{dup[['stock_id', 'date']].drop_duplicates().values.tolist()}")
    rows = long_df[long_df.duplicated(["stock_id", "date"], keep=False)]
    if not rows.empty:
        raise DataAbort(f"同一標的同一天有兩列：{rows[['stock_id', 'date']].drop_duplicates().values.tolist()[:20]}")


def total_return(close: pd.Series, div: pd.Series) -> pd.Series:
    """TR(第一天)＝1；TR(t)＝TR(t−1)×(close(t)＋div(t))÷close(t−1)（div 是除息日每股稅前股利）。"""
    c = close.to_numpy(float)
    d = div.reindex(close.index).fillna(0).to_numpy(float)
    g = np.ones(len(c))
    g[1:] = (c[1:] + d[1:]) / c[:-1]
    return pd.Series(np.cumprod(g), index=close.index)


def check_tr_vs_adj(px: dict[str, pd.DataFrame], tickers: list[str], max_pp: float, max_years: int,
                    abort: bool = True) -> dict:
    """TR 對 adj_close：每年報酬差 > max_pp 的「標的×年」列出；任一標的超過 max_years 年 → 中止。"""
    listed, bad_tickers = {}, {}
    for t in tickers:
        df = px[t]
        tr = total_return(df["close"], df["dividend"])
        adj = df["adj_close"]
        yrs = pd.Index(df.index.str[:4])
        rows = []
        for y in sorted(set(yrs)):
            m = yrs == y
            idx = np.flatnonzero(m)
            if len(idx) < 2:
                continue
            i0 = max(idx[0] - 1, 0)  # 前一年最後一天當起點（第一年用第一天）
            i1 = idx[-1]
            r_tr = tr.iloc[i1] / tr.iloc[i0] - 1
            r_adj = adj.iloc[i1] / adj.iloc[i0] - 1
            if abs(r_tr - r_adj) > max_pp / 100:
                rows.append({"year": y, "tr": float(r_tr), "adj": float(r_adj), "diff_pp": float((r_tr - r_adj) * 100)})
        if rows:
            listed[t] = rows
            if len(rows) > max_years:
                bad_tickers[t] = len(rows)
    if bad_tickers and abort:
        raise DataAbort(f"TR 跟 adj_close 每年差 > {max_pp} 個百分點超過 {max_years} 年：{bad_tickers}；明細 {listed}")
    return listed


def open_quality(px: dict[str, pd.DataFrame], trade_dates: dict[str, set[str]]) -> dict:
    """open＝high＝low＝close 且 volume>0 的日子；回傳每檔清單和成交日中的比例。"""
    out = {}
    for t, df in px.items():
        flat = df[(df["open"] == df["high"]) & (df["high"] == df["low"]) & (df["low"] == df["close"])
                  & (df["volume"] > 0)].index.tolist()
        td = trade_dates.get(t, set())
        hit = [d for d in flat if d in td]
        out[t] = {"days": flat, "on_trade_dates": hit, "share_of_trade_dates": len(hit) / len(td) if td else 0.0}
    return out


def volume_zero(px: dict[str, pd.DataFrame], trade_dates: dict[str, set[str]]) -> dict:
    out = {}
    for t, df in px.items():
        z = df.index[df["volume"] == 0].tolist()
        out[t] = {"days": z, "on_trade_dates": [d for d in z if d in trade_dates.get(t, set())]}
    return out


# ---------------------------------------------------------------- 無風險利率（DTB3 ＋ ^IRX 逐日補缺）

def build_rf(dtb3: pd.Series, irx: pd.Series, cal: list[str], check_days: int, max_mean_abs_pp: float,
             max_gap: int) -> tuple[pd.Series, dict]:
    """回傳（每個日期的殖利率 %，DTB3 缺的日子用 ^IRX 補）和紀錄。
    - 單位檢查：兩者都有的最近 check_days 個交易日（cal 裡的）平均絕對差 ≥ max_mean_abs_pp → 中止；
    - 補完後，在 cal 裡連續 > max_gap 個交易日兩者都沒有 → 中止。"""
    dtb3 = dtb3.dropna()
    irx = irx.dropna()
    both = [d for d in cal if d in dtb3.index and d in irx.index][-check_days:]
    mad = float(np.mean(np.abs(dtb3.loc[both].to_numpy() - irx.loc[both].to_numpy()))) if both else None
    fill_days = [d for d in irx.index if d not in dtb3.index]
    if fill_days and (mad is None or mad >= max_mean_abs_pp):
        raise DataAbort(f"^IRX 跟 DTB3 單位檢查不過：最近 {len(both)} 個共同交易日平均絕對差 {mad}（≥ {max_mean_abs_pp}）")
    y = pd.concat([dtb3, irx.loc[fill_days]]).sort_index()
    gap, worst, worst_at = 0, 0, None
    for d in cal:
        if d in y.index:
            gap = 0
        else:
            gap += 1
            if gap > worst:
                worst, worst_at = gap, d
    if worst > max_gap:
        raise DataAbort(f"DTB3 和 ^IRX 都缺連續 {worst} 個交易日（> {max_gap}），到 {worst_at}")
    used = sorted(d for d in fill_days if d in set(cal))
    return y, {"irx_fill_days": len(used), "irx_fill_dates": used[:100], "unit_check_mean_abs_pp": mad,
               "unit_check_days": len(both), "max_gap_trading_days": worst}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="R4-U1 資料下載（CI 用）")
    ap.add_argument("--out-dir", default="data/research")
    ap.add_argument("--registration", default=str(Path(__file__).resolve().parents[3] / "config" / "r4_u1_registration.json"))
    a = ap.parse_args(argv)
    reg = json.loads(Path(a.registration).read_text(encoding="utf-8"))
    try:
        meta = download_all(reg, a.out_dir)
    except DataAbort as e:
        print(f"中止：{e}")
        return 2
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
