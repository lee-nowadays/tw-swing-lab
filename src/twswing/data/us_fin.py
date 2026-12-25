"""美股各公司最近五季的營收和每股盈餘：抓 Yahoo（yfinance，非官方、免費）整理好的季報。

美國證管會有官方的免費資料，但要求程式留聯絡方式，沒留的會被擋（2026-12-25 試過 403），所以先用 Yahoo。
Yahoo 偶爾會漏一季，漏的就空著，不用別的數字補、也不拿全年去推算。
"""

from __future__ import annotations

import contextlib
import io
import math
import time
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from datetime import date

ROWS = {"rev": "Total Revenue", "eps": "Diluted EPS", "ni": "Net Income Common Stockholders", "sh": "Diluted Average Shares"}
KEEP = 5
WORKERS = 4
MAX_SECONDS = 420


def fetch_yahoo(ticker: str, currency: bool = False) -> dict | None:
    """一檔的原始季報：{ q: [{ end, rev, eps, ni, sh }], ccy }。currency＝要不要另外問記帳幣別（多一次請求）。"""
    import yfinance as yf
    t = yf.Ticker(ticker)
    df = t.quarterly_income_stmt
    if df is None or df.empty:
        return None
    q = []
    for day in df.columns:
        x = {"end": day.date().isoformat()}
        for k, row in ROWS.items():
            v = df.at[row, day] if row in df.index else None
            x[k] = float(v) if v is not None and math.isfinite(v) else None
        q.append(x)
    return {"q": q, "ccy": (t.info or {}).get("financialCurrency") if currency else "USD"}


def fetch_all(tickers: list[str], usd: set[str], fetch=fetch_yahoo, pause=time.sleep) -> dict[str, dict]:
    """usd：確定用美元記帳的（標普 500），不用另外問幣別。沒抓到的隔一下再試一次。錯誤訊息裡可能有代號，不印。"""
    got: dict[str, dict] = {}
    t0 = time.monotonic()

    def one(t):
        if time.monotonic() - t0 > MAX_SECONDS:
            return t, None
        try:
            return t, fetch(t, t not in usd)
        except Exception:  # noqa: BLE001
            return t, None

    for wait in (0, 15):
        left = [t for t in tickers if t not in got]
        if not left:
            break
        if wait:
            pause(wait)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), ThreadPoolExecutor(WORKERS) as ex:
            got |= {t: r for t, r in ex.map(one, left) if r}
    return got


def apart(a: str, b: str) -> int:
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def fill_gaps(q: list[dict]) -> list[dict]:
    """Yahoo 中間漏掉的季補一列空的，畫面上才看得出少了哪一季。"""
    out = q[:1]
    for x in q[1:]:
        for _ in range(round(apart(out[-1]["end"], x["end"]) / 91.3) - 1):
            y, m = divmod(int(out[-1]["end"][:4]) * 12 + int(out[-1]["end"][5:7]) - 1 + 3, 12)
            out.append({"end": f"{y}-{m + 1:02d}-{monthrange(y, m + 1)[1]}", "rev": None, "eps": None})
        out.append(x)
    return out


def summarize(raw: dict) -> dict | None:
    """整理成網頁要的：{ ccy, q: [舊…新 { end, rev, eps }], yoy, eps_ly }。

    - 去年同季：季底差 351～379 天的那一季（52 週制的公司每年差幾天）
    - 每股盈餘：股數和最近一季差四成以上（多半是股票分割、數字還沒改），或和「淨利 ÷ 股數」對不起來的，空著
    - 不是用美元記帳的（例如台灣 ADR），Yahoo 沒說每股是一股還是一單位 ADR，只給營收
    """
    q = sorted((x for x in raw["q"] if x["rev"] is not None or x["eps"] is not None), key=lambda x: x["end"])
    if not q or not raw.get("ccy"):
        return None
    new, out = q[-1], []
    for x in q[-KEEP:]:
        eps = x["eps"] if raw["ccy"] == "USD" else None
        if eps is not None and x["sh"] and new["sh"] and not 1 / 1.4 < x["sh"] / new["sh"] < 1.4:
            eps = None
        if eps is not None and x["sh"] and x["ni"] is not None and abs(x["ni"] / x["sh"] - eps) > max(0.1, 0.25 * abs(eps)):
            eps = None
        out.append({"end": x["end"], "rev": x["rev"], "eps": None if eps is None else round(eps, 2)})
    out = fill_gaps([x for x in out if x["rev"] is not None or x["eps"] is not None])[-KEEP:]
    if not out:
        return None
    new = out[-1]
    ago = next((x for x in out if 351 <= apart(x["end"], new["end"]) <= 379), None)
    yoy = (new["rev"] / ago["rev"] - 1) * 100 if ago and new["rev"] is not None and ago["rev"] and ago["rev"] > 0 else None
    return {"ccy": raw["ccy"], "q": out, "yoy": None if yoy is None else round(yoy, 1), "eps_ly": ago["eps"] if ago and new["eps"] is not None else None}
