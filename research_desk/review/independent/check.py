"""獨立複核：只依各交易台 SPEC.md 的規則文字重寫訊號與模擬（2026-12-23）。

只用 research_traders/engine.py 的 load_tw / load_us / synth_lev 讀資料；訊號、模擬、統計全部自己寫。
用法：python -I research_desk/review/independent/check.py <repo_root> <etf.csv.gz> <rates.csv.gz> <out.json>
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

REPO, ETF, RATES, OUT = sys.argv[1:5]
sys.path.insert(0, f"{REPO}/research_traders")
from engine import load_tw, load_us, synth_lev  # noqa: E402  （只用來讀資料）

OOS = pd.Timestamp("2022-01-01")
TW_BUY, TW_SELL = 0.001425 * 0.6 + 0.001, 0.001425 * 0.6 + 0.001 + 0.001
US_SIDE = 0.001
TW_START, TW_END = pd.Timestamp("2016-01-01"), pd.Timestamp("2026-12-16")
US_START = pd.Timestamp("2001-01-01")


# ---------------------------------------------------------------- 統計
def st(r):
    """年化（交易日數/252，和共同約定一樣）、最大跌幅、Sharpe。"""
    r = r.dropna()
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    mdd = (eq / eq.cummax() - 1).min()
    sh = r.mean() / r.std() * np.sqrt(252) if r.std() > 0 else 0.0
    return {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 1), "sharpe": round(float(sh), 2)}


def st_cal(r):
    """另一種年化：用日曆年數（只當參考）。"""
    r = r.dropna()
    eq = (1 + r).cumprod()
    yrs = (r.index[-1] - r.index[0]).days / 365.25
    return round((eq.iloc[-1] ** (1 / yrs) - 1) * 100, 2)


def three(r):
    return {"all": st(r), "is": st(r[r.index < OOS]), "oos": st(r[r.index >= OOS])}


# ---------------------------------------------------------------- 通用逐日模擬（部位漂移）
def sim(dates, O, C, targets, buy, sell, cash_rate=None):
    """dates：交易日；O、C：DataFrame（欄＝資產）；targets：list，第 i 個元素＝第 i 天開盤要調到的權重 dict（None＝不動）。
    buy/sell：dict 資產→成本率。cash_rate：每天現金的日利率（Series 或 None）。回傳日報酬 Series。"""
    syms = list(O.columns)
    o, c = O.values, C.values
    pos = np.zeros(len(syms))
    cash = 1.0
    nav_prev = 1.0
    out = np.zeros(len(dates))
    cr = cash_rate.values if cash_rate is not None else np.zeros(len(dates))
    bb = np.array([buy[s] for s in syms])
    ss = np.array([sell[s] for s in syms])
    for i in range(len(dates)):
        if i > 0:
            pos = pos * o[i] / c[i - 1]
        tg = targets[i]
        if tg is not None:
            nav = cash + pos.sum()
            want = np.array([tg.get(s, 0.0) for s in syms]) * nav
            d = want - pos
            cost = (np.clip(d, 0, None) * bb).sum() + (np.clip(-d, 0, None) * ss).sum()
            cash = cash - d.sum() - cost
            pos = want
        pos = pos * c[i] / o[i]
        cash = cash * (1 + cr[i])
        nav = cash + pos.sum()
        out[i] = nav / nav_prev - 1
        nav_prev = nav
    return pd.Series(out, index=dates)


def latch_band(close, n=200, band=0.02):
    """收盤 > MA×(1+band) 轉多、< MA×(1−band) 轉空，中間維持。"""
    ma = close.rolling(n).mean()
    st_ = np.full(len(close), np.nan)
    cur = np.nan
    for i, (c, m) in enumerate(zip(close.values, ma.values)):
        if not np.isnan(m):
            if c > m * (1 + band):
                cur = 1.0
            elif c < m * (1 - band):
                cur = 0.0
            elif np.isnan(cur):
                cur = 0.0  # 第一次還在帶內：當空頭（2015 年底加權在 200 日線下，不影響 2016 起）
        st_[i] = cur
    return pd.Series(st_, index=close.index)


def decisions_to_exec(dec):
    """決定日（收盤）→ 下一個交易日開盤成交：targets[i] = dec[i-1]，只在改變時下單。"""
    tg = [None] * len(dec)
    last = None
    for i in range(1, len(dec)):
        d = dec[i - 1]
        if d is not None and d != last:
            tg[i] = d
            last = d
    return tg


# ================================================================ 資料
tw = load_tw(REPO)
us, dtb3 = load_us(ETF, RATES)
fx = pd.read_csv(f"{REPO}/research_new/data/usdtwd.csv", parse_dates=["observation_date"]).set_index("observation_date").DEXTAUS.dropna()
raw_tw = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"])
turn0050 = raw_tw[raw_tw.stock_id == "0050"].set_index("date").turnover.astype(float).sort_index()

taiex = tw["TAIEX"].close
tw_days = tw["0050"].index
res = {}


def tw_window(r):
    return r[(r.index >= TW_START) & (r.index <= TW_END)]


# ---------------------------------------------------------------- 台幣利率假設（fx SPEC 第 2 節）
disc = pd.Series({"2015-12-18": 1.625, "2016-03-25": 1.50, "2016-07-01": 1.375, "2020-03-20": 1.125,
                  "2022-03-18": 1.375, "2022-06-17": 1.50, "2022-09-23": 1.625, "2022-12-16": 1.75,
                  "2023-03-24": 1.875, "2024-03-22": 2.00})
disc.index = pd.to_datetime(disc.index)


def twd_rate(days):
    d = disc.reindex(days.union(disc.index)).ffill().reindex(days)
    return (d - 1.2).clip(lower=0.05)  # 年利率 %


def asof_before(series, days, strict=True, lag_obs=0):
    """對每個台股日 d，取 series 中日期 < d（strict）或 ≤ d 的最後一個值；lag_obs 再往前幾個觀測值。"""
    s = series.dropna()
    pos = np.searchsorted(s.index.values, days.values, side="left" if strict else "right") - 1 - lag_obs
    v = np.where(pos >= 0, s.values[np.clip(pos, 0, None)], np.nan)
    return pd.Series(v, index=days)


# ================================================================ 基準（自我驗證）
def site_rule_dec():
    s = latch_band(taiex).reindex(tw_days).ffill()
    return [({"00631L": 1.0} if v == 1 else {"0050": 1.0}) if not np.isnan(v) else None for v in s.values]


TWO = pd.DataFrame({k: tw[k].open.reindex(tw_days) for k in ["0050", "00631L"]}).ffill()
TWC = pd.DataFrame({k: tw[k].close.reindex(tw_days) for k in ["0050", "00631L"]}).ffill()
TWB = {"0050": TW_BUY, "00631L": TW_BUY}
TWS = {"0050": TW_SELL, "00631L": TW_SELL}


def run_tw(dec, start=TW_START):
    """dec：每個台股日收盤的目標（None＝沒有訊號）。從 start 那天開盤起算。"""
    days = tw_days[tw_days <= TW_END]
    i0 = days.searchsorted(start)
    dec = list(dec[: len(days)])
    tg = [None] * len(days)
    last = None
    for i in range(i0, len(days)):
        d = dec[i - 1]
        if d is not None and d != last:
            tg[i] = d
            last = d
    sub = slice(i0, len(days))
    r = sim(days[sub], TWO.loc[days[sub]], TWC.loc[days[sub]], tg[sub], TWB, TWS)
    return r


b1 = run_tw([{"0050": 1.0}] * len(tw_days))
b2 = run_tw(site_rule_dec())
res["基準檢查"] = {"0050 抱著": three(b1), "網站台股規則": three(b2)}
print("B1", three(b1)["all"], "B2", three(b2)["all"])


# ================================================================ fx D01：USD/TWD < 60 日均線 → 00631L，否則 0050
# 只交易台股 ETF：t 日收盤決策可用 DEXTAUS 日期 ≤ t（t+1 開盤前已知）。
def fx_ma_signal(days, n, strict):
    fxv = fx.values
    fxi = fx.index.values
    ma = fx.rolling(n).mean().values
    pos = np.searchsorted(fxi, days.values, side="left" if strict else "right") - 1
    last = np.where(pos >= 0, fxv[np.clip(pos, 0, None)], np.nan)
    mav = np.where(pos >= 0, ma[np.clip(pos, 0, None)], np.nan)
    return pd.Series(last, index=days), pd.Series(mav, index=days)


lastfx, mafx = fx_ma_signal(tw_days, 60, strict=False)
d01 = [({"00631L": 1.0} if a < m else {"0050": 1.0}) if not np.isnan(m) else None for a, m in zip(lastfx, mafx)]
r_d01 = run_tw(d01)
res["fx D01 主格（原始版）"] = three(r_d01)
print("D01", three(r_d01))
# 敏感度：保守時點（匯率日期 < t）
lastfx_c, mafx_c = fx_ma_signal(tw_days, 60, strict=True)
d01c = [({"00631L": 1.0} if a < m else {"0050": 1.0}) if not np.isnan(m) else None for a, m in zip(lastfx_c, mafx_c)]
res["fx D01 保守時點（參考）"] = three(run_tw(d01c))


# ================================================================ fx D07：網站規則多頭 → 00631L；空頭時 利差>1% 且 USD/TWD > 120 日均線 → 美元國庫券（未避險），否則 0050
# 會交易美國資產 → 保守時點：DEXTAUS、dtb3 都只用日期 < t。
# 美元國庫券（USD）指數：每個 dtb3 觀測日乘 (1+dtb3/100/252)。台幣價值（台股日 d）＝ 指數（日期 < d 最後值）× DEXTAUS（日期 < d 最後值）。
# t 日收盤決策 → 國庫券以 DEXTAUS(t)×指數(t) 成交＝台股 t+1 日的估值；所以國庫券的「開盤價」＝當天估值（隔夜吃到變動、盤中不動）。
tb_idx = (1 + dtb3.dropna() / 100 / 252).cumprod()
tb_twd = asof_before(tb_idx, tw_days) * asof_before(fx, tw_days)
spread = asof_before(dtb3, tw_days) - twd_rate(tw_days)
lf7, ma7 = fx_ma_signal(tw_days, 120, strict=True)
site = latch_band(taiex).reindex(tw_days).ffill()


def d07_dec(th=1.0, bear_asset="BILL"):
    out = []
    for s, sp, a, m in zip(site.values, spread.values, lf7.values, ma7.values):
        if np.isnan(s) or np.isnan(m):
            out.append(None)
        elif s == 1:
            out.append({"00631L": 1.0})
        elif sp > th and a > m:
            out.append({bear_asset: 1.0})
        else:
            out.append({"0050": 1.0})
    return out


def run_fx(dec, fx_cost=0.001):
    days = tw_days[tw_days <= TW_END]
    O = TWO.copy()
    C = TWC.copy()
    O["BILL"] = tb_twd
    C["BILL"] = tb_twd
    i0 = days.searchsorted(TW_START)
    tg = [None] * len(days)
    last = None
    for i in range(i0, len(days)):
        d = dec[i - 1]
        if d is not None and d != last:
            tg[i] = d
            last = d
    sub = slice(i0, len(days))
    return sim(days[sub], O.loc[days[sub]], C.loc[days[sub]], tg[sub],
               {**TWB, "BILL": fx_cost}, {**TWS, "BILL": fx_cost})


r_d07 = run_fx(d07_dec())
res["fx D07 主格（原始版）"] = three(r_d07)
print("D07", three(r_d07))
dd = pd.Series([list(d.keys())[0] if d else None for d in d07_dec()], index=tw_days)
dd = dd[(dd.index >= TW_START) & (dd.index <= TW_END)]
res["fx D07 主格（原始版）"]["bill_days_pct"] = round(float((dd == "BILL").mean() * 100), 1)


# ================================================================ risk：疊加層（R01 VaR 預算、R04 CPPI 年度重設）
# 收盤 t 算 m，t+1 開盤成交；只有 |m − 實際曝險| ≥ 10 點，或 m 是 0/1 且差 ≥ 2 點才下單。現金：美股賺國庫券、台股 0。
def overlay(o, c, start, end, rule, buy, sell, cash_daily):
    days = c.index[(c.index >= start) & (c.index <= end)]
    i0 = c.index.searchsorted(days[0])
    ov, cv = o.values, c.values
    cr = cash_daily.reindex(c.index).ffill().fillna(0).values
    nav = 1.0
    pos = 0.0
    cash = 1.0
    state = rule.init(c, i0)
    m = state.pop("m0")
    rets, ms = [], []
    nav_prev = 1.0
    for i in range(i0, i0 + len(days)):
        # 開盤：隔夜
        if pos != 0:
            pos *= ov[i] / cv[i - 1]
        navo = pos + cash
        x = pos / navo
        if (abs(m - x) >= 0.10) or (m in (0.0, 1.0) and abs(m - x) >= 0.02):
            want = m * navo
            d = want - pos
            cost = d * buy if d > 0 else -d * sell
            cash -= d + cost
            pos = want
        pos *= cv[i] / ov[i]
        cash *= 1 + cr[i]
        nav = pos + cash
        rets.append(nav / nav_prev - 1)
        nav_prev = nav
        m = rule.step(i, nav, c)  # 收盤算出下一天要的 m
        ms.append(m)
    return pd.Series(rets, index=days), pd.Series(ms, index=days)


class CPPI:
    def __init__(self, cushion=0.20):
        self.cu = cushion
        self.M = 1 / cushion

    def init(self, c, i0):
        self.F = 1.0 * (1 - self.cu)
        self.idx = c.index
        return {"m0": min(1.0, max(0.0, self.M * (1 - self.F)))}

    def step(self, i, nav, c):
        d = self.idx[i]
        if i + 1 >= len(self.idx) or self.idx[i + 1].year != d.year:  # 每年最後一個交易日收盤重設底線
            self.F = nav * (1 - self.cu)
        return float(min(1.0, max(0.0, self.M * (nav - self.F) / nav)))


class VaRBudget:
    def __init__(self, budget=0.025, lam=0.94):
        self.b, self.lam = budget, lam

    def init(self, c, i0):
        r = c.pct_change()
        self.r = r.values
        s2 = np.nan
        sig = np.full(len(r), np.nan)
        for j in range(1, len(r)):
            if np.isnan(s2):
                if j >= 21:
                    s2 = np.nanvar(self.r[1:21])  # 用最前面 20 天報酬的變異數起始
                    s2 = self.lam * s2 + (1 - self.lam) * self.r[j] ** 2
            else:
                s2 = self.lam * s2 + (1 - self.lam) * self.r[j] ** 2
            sig[j] = np.sqrt(s2) if not np.isnan(s2) else np.nan
        self.sig = sig
        return {"m0": self.m(i0 - 1)}

    def m(self, j):
        return float(min(1.0, self.b / (1.645 * self.sig[j])))

    def step(self, i, nav, c):
        return self.m(i)


rf_d = dtb3 / 100 / 252
qqq = us["QQQ"]
US_END = pd.Timestamp("2026-12-17")
r_cppi_qqq, m_cq = overlay(qqq.open, qqq.close, US_START, US_END, CPPI(), US_SIDE, US_SIDE, rf_d)
res["risk R04 CPPI 20% on QQQ"] = three(r_cppi_qqq)
res["risk R04 CPPI 20% on QQQ"]["avg_exposure"] = round(float(m_cq.mean() * 100), 1)
print("R04 QQQ", three(r_cppi_qqq))
t50 = tw["0050"]
r_cppi_50, m_c5 = overlay(t50.open, t50.close, TW_START, TW_END, CPPI(), TW_BUY, TW_SELL, pd.Series(0.0, index=t50.index))
res["risk R04 CPPI 20% on 0050"] = three(r_cppi_50)
print("R04 0050", three(r_cppi_50))
tq = synth_lev(qqq, 3, real=us["TQQQ"], rf=dtb3)
r_var_tq, m_vt = overlay(tq.open, tq.close, US_START, US_END, VaRBudget(), US_SIDE, US_SIDE, rf_d)
res["risk R01 VaR 2.5% on TQQQ"] = three(r_var_tq)
res["risk R01 VaR 2.5% on TQQQ"]["avg_m"] = round(float(m_vt.mean() * 100), 1)
print("R01 TQQQ", three(r_var_tq), m_vt.mean())
# 基礎部位（無疊加）自我驗證
class Hold:
    def init(self, c, i0):
        return {"m0": 1.0}

    def step(self, i, nav, c):
        return 1.0


res["risk 基礎部位檢查"] = {
    "QQQ": three(overlay(qqq.open, qqq.close, US_START, US_END, Hold(), US_SIDE, US_SIDE, rf_d)[0]),
    "TQQQ": three(overlay(tq.open, tq.close, US_START, US_END, Hold(), US_SIDE, US_SIDE, rf_d)[0]),
}
print(res["risk 基礎部位檢查"])


# ================================================================ mm MM05：0050 隔夜／盤中拆解（零成本）
# 還原價（load_tw：除息、分割都調整），所以除息日的跳空不算進隔夜。
def mm05(sym="0050", risk=False):
    p = tw[sym]
    p = p[(p.index <= TW_END)]
    on = (p.open / p.close.shift(1) - 1)
    intra = (p.close / p.open - 1)
    out = {}
    for name, seg in [("隔夜", on), ("盤中", intra)]:
        r = seg[(seg.index >= TW_START)].fillna(0.0)
        if risk:
            r = mm_risk(r, seg_kind=name)
        out[name] = three(r)
        out[name]["算術年化"] = round(float(r.mean() * 252 * 100), 2)
        out[name]["日曆年化"] = st_cal(r)
    return out


def mm_risk(r, seg_kind, day_lim=-0.02, mon_lim=-0.05, pause=5):
    """方向性帳風控：單日損益 ≤ −2% → 下一個成交點平倉、停 5 個交易日；當月累計 ≤ −5% → 平倉停到月底。
    零成本下「平倉」＝之後的報酬不計，直到恢復。是否持有第 i 天的部位，在第 i−1 天收盤（隔夜）或第 i 天開盤（盤中）前決定：
    第 i 天的部位在第 i−1 天收盤決定，只有當時沒有被停權才持有（月停損停到月底，所以下個月第一天也不持有）。"""
    vals = r.values
    idx = r.index
    out = np.zeros(len(vals))
    off_until = -1
    blocked_month = None
    mstart = 1.0
    nav = 1.0
    for i in range(len(vals)):
        if i > 0 and idx[i].month != idx[i - 1].month:
            mstart = nav
        # 隔夜部位在 i−1 收盤買：當時若在月停權（屬於 i−1 那個月），第 i 天就不持有
        prev_month_block = blocked_month is not None  # 盤中部位也是前一天收盤決定隔天開盤買，同理
        active = i > off_until and not prev_month_block
        if i > 0 and idx[i].month != idx[i - 1].month:
            blocked_month = None
        if active:
            out[i] = vals[i]
            nav *= 1 + vals[i]
            if vals[i] <= day_lim:
                off_until = i + pause
            if nav / mstart - 1 <= mon_lim:
                blocked_month = idx[i].month
    return pd.Series(out, index=idx)


res["mm MM05 0050 零成本 無風控"] = mm05()
res["mm MM05 0050 零成本 套風控（參考）"] = mm05(risk=True)
print("MM05", json.dumps(res["mm MM05 0050 零成本 無風控"], ensure_ascii=False, default=float))
print("MM05r", json.dumps(res["mm MM05 0050 零成本 套風控（參考）"], ensure_ascii=False, default=float))


# ================================================================ prop L3：台幣 20 日升值 ≥0.5% → 0050 100%；貶值 ≥0.5% → 空手；中間維持
# fx_t ＝ DEXTAUS（日期 < t 的最後值）÷ 20 個觀測值前 − 1。收盤決定、隔天開盤成交。
# 風控：R2 流動性（0050 部位 ≤ 決策日 20 日均成交金額 25%，帳本 3 億隨淨值成長；沒買足之後每天補）、
# R4 收盤 ≤ 進場價×0.92 → 隔天開盤出，等訊號歸零或 20 個交易日；R6 單日 ≤ −3% → 隔天開盤全平、當天不進；
# R7 當月 ≤ −8% → 全平到月底；R8 從高點 ≤ −15% → 全平、冷卻 20 個交易日、之後以當時淨值為新高點。
def l3(lookback=20, band=0.005, risk=True, liq=True, book=3e8, liq_mode="position"):
    days = tw_days[(tw_days >= TW_START) & (tw_days <= TW_END)]
    allp = tw["0050"]
    a = asof_before(fx, tw_days, strict=True)
    b = asof_before(fx, tw_days, strict=True, lag_obs=lookback)
    chg = a / b - 1
    sig = np.full(len(tw_days), np.nan)
    cur = 0.0
    for j, v in enumerate(chg.values):
        if not np.isnan(v):
            if v <= -band:
                cur = 1.0
            elif v >= band:
                cur = 0.0
        sig[j] = cur
    sig = pd.Series(sig, index=tw_days)
    adv = turn0050.rolling(20).mean().reindex(tw_days).ffill()
    O = allp.open.reindex(tw_days).values
    Cc = allp.close.reindex(tw_days).values
    i0 = tw_days.searchsorted(days[0])
    i1 = tw_days.searchsorted(days[-1])
    pos = 0.0  # 0050 市值（以初始淨值 1 為單位）
    cash = 1.0
    nav_prev = 1.0
    peak = 1.0
    mstart = 1.0
    entry_px = None
    flat_next = False
    no_entry_day = -1
    r4_block_until = -1
    r4_wait_zero = False
    r7_month = None
    r8_until = -1
    rets = []
    fires = {"R4": 0, "R6": 0, "R7": 0, "R8": 0}
    for i in range(i0, i1 + 1):
        d = tw_days[i]
        if d.month != tw_days[i - 1].month:
            mstart = nav_prev
            r7_month = None
        if pos:
            pos *= O[i] / Cc[i - 1]
        navo = pos + cash
        s = sig.values[i - 1]
        if r4_wait_zero and s == 0:
            r4_wait_zero = False
        if flat_next:
            if pos:
                cash += pos * (1 - TW_SELL)
                pos = 0.0
                entry_px = None
            flat_next = False
        else:
            blocked = risk and (i == no_entry_day or r7_month is not None or i < r8_until
                                or (r4_wait_zero and i < r4_block_until))
            if s == 1 and not blocked:
                cap = navo
                if liq and liq_mode == "position":
                    cap = min(navo, 0.25 * adv.values[i - 1] / (book))
                if liq and liq_mode == "daily_add":  # 診斷：研究員程式的做法（上限只管每天加碼金額）
                    if pos > 0 and pos >= 0.9 * navo:
                        cap = pos
                    else:
                        cap = min(navo, pos + 0.25 * adv.values[i - 1] / book)
                if cap - pos > (0.01 * navo if liq_mode == "position" else 1e-12):
                    buy = cap - pos
                    cash -= buy * (1 + TW_BUY)
                    pos = cap
                    if entry_px is None:
                        entry_px = O[i]
            elif s == 0 and pos:
                cash += pos * (1 - TW_SELL)
                pos = 0.0
                entry_px = None
        pos *= Cc[i] / O[i]
        nav = pos + cash
        r = nav / nav_prev - 1
        rets.append(r)
        nav_prev = nav
        peak = max(peak, nav)
        if risk:
            if pos and entry_px is not None and Cc[i] <= entry_px * 0.92:
                flat_next = True
                r4_wait_zero = True
                r4_block_until = i + 1 + 20
                fires["R4"] += 1
            if r <= -0.03:
                flat_next = True
                no_entry_day = i + 1
                fires["R6"] += 1
            if nav / mstart - 1 <= -0.08 and r7_month is None:
                flat_next = True
                r7_month = d.month
                fires["R7"] += 1
            if nav / peak - 1 <= -0.15:
                flat_next = True
                r8_until = i + 1 + 20
                peak = nav
                fires["R8"] += 1
    # 帳本用「初始 3 億」×淨值算流動性：book 參數是 3 億 → 部位上限（以初始淨值為單位）= 0.25×ADV/3e8
    return pd.Series(rets, index=tw_days[i0:i1 + 1]), fires


r_l3, f_l3 = l3()
res["prop L3 主格（套風控＋流動性）"] = three(r_l3)
res["prop L3 主格（套風控＋流動性）"]["fires"] = f_l3
r_l3n, _ = l3(risk=False, liq=False)
res["prop L3 不套風控、無流動性上限"] = three(r_l3n)
r_l3l, f_l3l = l3(risk=True, liq=False)
res["prop L3 套風控、無流動性上限（參考）"] = three(r_l3l)
print("L3", three(r_l3), f_l3)
print("L3 norisk", three(r_l3n), "risk-noliq", three(r_l3l))


# ================================================================ fund F01：加權 > 200MA×1.02 → 0050 95%；< ×0.98 → 70%；中間維持；兩次調整之間漂移
def f01(band=0.02, low=0.70):
    s = latch_band(taiex, 200, band).reindex(tw_days).ffill()
    dec = [({"0050": 0.95} if v == 1 else {"0050": low}) if not np.isnan(v) else None for v in s.values]
    return run_tw(dec)


r_f01 = f01()
res["fund F01 主格（±2%、低水位 70%）"] = three(r_f01)
print("F01", three(r_f01))


# ================================================================ quant Q02：美股類股 ETF 共整合配對（SPY 避險 beta）
SECT = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]


def adf_t(e):
    """ADF：Δe_t = γ e_{t−1} + φ Δe_{t−1} + ε（無常數、落後 1 期），回傳 γ 的 t 值。"""
    de = np.diff(e)
    y = de[1:]
    X = np.column_stack([e[1:-1], de[:-1]])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    s2 = resid @ resid / (len(y) - 2)
    cov = s2 * np.linalg.inv(X.T @ X)
    return beta[0] / np.sqrt(cov[0, 0])


def q02(entry=2.0, exit_=0.0, stop=4.0, form=252, trade=126, maxpairs=5, gross=0.40,
        hedge_cap=0.5, dd_stop=0.10, pause=21, cost=US_SIDE, borrow=0.0025, borrow_hedge=True, reverse=False, ddof=1, enter_beyond_stop=False, dd_needs_pos=False):
    syms = SECT + ["SPY"]
    idx = us["SPY"].close.index
    idx = idx[idx >= pd.Timestamp("1999-01-01")]
    O = pd.DataFrame({s: us[s].open.reindex(idx) for s in syms}).ffill()
    C = pd.DataFrame({s: us[s].close.reindex(idx) for s in syms}).ffill()
    L = np.log(C[SECT])
    R = C.pct_change()
    beta = pd.DataFrame({s: R[s].rolling(120).cov(R["SPY"]) / R["SPY"].rolling(120).var() for s in SECT})
    rf = dtb3.reindex(idx).ffill().fillna(0).values / 100 / 252
    ov, cv = O.values, C.values
    col = {s: j for j, s in enumerate(syms)}
    # 形成日：每年 6 月、12 月最後一個交易日
    me = pd.Series(idx, index=idx)
    last_of_month = me.groupby([idx.year, idx.month]).max()
    fdays = [d for d in last_of_month.values if pd.Timestamp(d).month in (6, 12)
             and pd.Timestamp(d) >= pd.Timestamp("2000-12-01")]
    fpos = [idx.get_loc(pd.Timestamp(d)) for d in fdays]
    books = []  # 每個交易期一組配對
    nform_empty = 0
    npairs = 0
    for f in fpos:
        if f + 1 >= len(idx):
            continue
        cand = []
        for a_ in range(9):
            for b_ in range(a_ + 1, 9):
                y, x = (SECT[b_], SECT[a_]) if reverse else (SECT[a_], SECT[b_])
                ly = L[y].values[f - form + 1:f + 1]
                lx = L[x].values[f - form + 1:f + 1]
                X = np.column_stack([np.ones(form), lx])
                (a, b), *_ = np.linalg.lstsq(X, ly, rcond=None)
                if not (0.3 <= b <= 3):
                    continue
                e = ly - a - b * lx
                t = adf_t(e)
                if t < -3.34:
                    cand.append((t, y, x, a, b, e.mean(), e.std(ddof=ddof)))
        cand.sort()
        sel = cand[:maxpairs]
        if not sel:
            nform_empty += 1
        npairs += len(sel)
        for t, y, x, a, b, mu, sd in sel:
            books.append({"y": y, "x": x, "a": a, "b": b, "mu": mu, "sd": sd, "start": f + 1, "end": f + trade,
                          "state": 0, "dead": False})
    n = len(idx)
    pos = np.zeros(len(syms))  # 各標的市值（帶正負號）
    cash = 1.0
    nav_prev = 1.0
    peak = 1.0
    off_until = -1
    flat_next = False
    rets = np.zeros(n)
    stops = 0
    entries = 0
    zstops = 0
    first = idx.searchsorted(US_START)
    for bk in books:
        bk["cur"] = None  # 這個配對目前兩腳的市值（隨價格漂移）
    for i in range(first, n):
        if i > first:
            g_on = ov[i] / cv[i - 1]
            pos = pos * g_on
            for bk in books:
                if bk["cur"] is not None:
                    for s in bk["cur"]:
                        bk["cur"][s] *= g_on[col[s]]
            navo = cash + pos.sum()
            # ---- 開盤執行前一天收盤的決定
            if flat_next or i < off_until:
                flat_next = False
                for bk in books:
                    bk["cur"] = None
            else:
                g_used = sum(sum(abs(v) for v in bk["cur"].values()) for bk in books if bk["cur"] is not None) / navo
                for bk in books:
                    active = bk["start"] <= i - 1 <= bk["end"] and bk["state"] != 0
                    if not active:
                        bk["cur"] = None
                        continue
                    if bk["cur"] is None:  # 新進場（或回撤停損冷卻後照當時狀態重進）
                        g = gross
                        if g_used + g > 2.0 - hedge_cap:  # 總曝險 ≤ 200%（預留避險上限）
                            g = 2.0 - hedge_cap - g_used
                            if g < 0.20:
                                continue
                        bk["cur"] = {bk["y"]: g / (1 + bk["b"]) * bk["state"] * navo,
                                     bk["x"]: -g * bk["b"] / (1 + bk["b"]) * bk["state"] * navo}
                        g_used += g
                        entries += 1
            want = np.zeros(len(syms))
            for bk in books:
                if bk["cur"] is not None:
                    for s, v in bk["cur"].items():
                        want[col[s]] += v
            if np.any(want[:9] != 0):
                bsum = sum(want[col[s]] / navo * beta[s].values[i - 1] for s in SECT)
                want[col["SPY"]] = float(np.clip(-bsum, -hedge_cap, hedge_cap)) * navo
            d = want - pos
            if np.abs(d).sum() > 1e-9:
                cash -= d.sum() + np.abs(d).sum() * cost
                pos = want
        # ---- 盤中
        grow = cv[i] / ov[i]
        pos = pos * grow
        for bk in books:
            if bk["cur"] is not None:
                for s in bk["cur"]:
                    bk["cur"][s] *= grow[col[s]]
        cash = cash * (1 + rf[i]) - np.clip(-(pos if borrow_hedge else pos[:9]), 0, None).sum() * borrow / 252
        nav = cash + pos.sum()
        rets[i] = nav / nav_prev - 1
        nav_prev = nav
        # ---- 收盤：更新配對訊號
        for bk in books:
            if not (bk["start"] <= i <= bk["end"]):
                if i > bk["end"]:
                    bk["state"] = 0
                continue
            if bk["dead"]:
                bk["state"] = 0
                continue
            sp = np.log(cv[i, col[bk["y"]]]) - bk["a"] - bk["b"] * np.log(cv[i, col[bk["x"]]])
            z = (sp - bk["mu"]) / bk["sd"]
            if bk["state"] != 0 and abs(z) > stop:
                bk["state"] = 0
                bk["dead"] = True
                zstops += 1
            elif bk["state"] == 1 and z >= exit_:
                bk["state"] = 0
            elif bk["state"] == -1 and z <= exit_:
                bk["state"] = 0
            elif bk["state"] == 0 and entry < abs(z) and (enter_beyond_stop or abs(z) <= stop):
                bk["state"] = -1 if z > 0 else 1
            if i == bk["end"]:
                bk["state"] = 0
        peak = max(peak, nav)
        has_pos = np.abs(pos).sum() / nav > 0.05
        if i >= off_until and nav / peak - 1 <= -dd_stop and (has_pos or not dd_needs_pos):
            flat_next = True
            off_until = i + 1 + pause
            peak = nav
            stops += 1
        if i == off_until - 1:
            peak = nav
    r = pd.Series(rets, index=idx)
    r = r[(r.index >= US_START) & (r.index <= US_END)]
    return r, {"pairs_selected": npairs, "empty_formations": nform_empty, "entries": entries,
               "z_stops": zstops, "dd_stops": stops}


r_q02, info_q02 = q02()
res["quant Q02 主格（進場 z2）"] = three(r_q02)
res["quant Q02 主格（進場 z2）"]["info"] = info_q02
print("Q02", three(r_q02), info_q02)
res["quant Q02 敏感度：SPY 避險空單不收借券費"] = three(q02(borrow_hedge=False)[0])
r_rev, info_rev = q02(reverse=True)
res["quant Q02 敏感度：配對 y/x 方向對調"] = {**three(r_rev), "info": info_rev}
print("Q02 nohedgefee", res["quant Q02 敏感度：SPY 避險空單不收借券費"]["all"], "rev", res["quant Q02 敏感度：配對 y/x 方向對調"])


# ================================================================ 看過研究員程式後加的診斷（只用來解釋差異）
# D01：研究員把「t+1」讀成「下一個台股交易日」（DEXTAUS 日期 < 下一個台股開盤日），連假期間公布的匯率也算進去。
nxt = tw_days[1:].append(pd.DatetimeIndex([tw_days[-1] + pd.Timedelta(days=1)]))
fxma60 = fx.rolling(60).mean()
a_n = asof_before(fx, nxt).values
m_n = asof_before(fxma60, nxt).values
d01n = [({"00631L": 1.0} if a < m else {"0050": 1.0}) if not np.isnan(m) else None for a, m in zip(a_n, m_n)]
res["診斷 fx D01：匯率用『日期 < 下一個台股交易日』"] = three(run_tw(d01n))
print("D01 nextsession", res["診斷 fx D01：匯率用『日期 < 下一個台股交易日』"])
r_l3d, f_l3d = l3(liq_mode="daily_add")
res["診斷 prop L3：流動性上限只限制『每天加碼金額』（研究員做法）"] = {**three(r_l3d), "fires": f_l3d}
res["prop L3 套風控、無流動性上限（參考）"]["fires"] = f_l3l
print("L3 dailyadd", three(r_l3d), f_l3d, "noliq fires", f_l3l)
for nm, kw in [("ddof0", dict(ddof=0)), ("進場不看 z>4", dict(enter_beyond_stop=True)),
               ("回撤停損只在有部位時", dict(dd_needs_pos=True)),
               ("三者合併", dict(ddof=0, enter_beyond_stop=True, dd_needs_pos=True))]:
    rr_, ii_ = q02(**kw)
    res[f"診斷 quant Q02：{nm}"] = {**three(rr_), "info": ii_}
    print("Q02", nm, three(rr_)["all"], three(rr_)["is"], three(rr_)["oos"], ii_)


# ================================================================ 和研究員的數字對照（只讀他們的 results_local.json 當資料）
def _theirs():
    D = f"{REPO}/research_desk"
    fxr = json.load(open(f"{D}/fx/results_local.json"))["results"]
    rk = json.load(open(f"{D}/risk/results_local.json"))["overlays"]
    mm = json.load(open(f"{D}/mm/results_local.json"))["strategies"]["MM05"]["cells"]
    pr = json.load(open(f"{D}/prop/results_local.json"))["results"]
    fd = json.load(open(f"{D}/fund/results_local.json"))
    qt = json.load(open(f"{D}/quant/results_local.json"))["Q02 美股類股共整合配對"]["進場z2.0"]

    def p3(x):
        return {k: {"cagr": x[k]["cagr"], "mdd": x[k]["mdd"]} for k in ("all", "is", "oos")}

    def mmcell(seg):
        c = [c for c in mm if c["sym"] == "0050" and c["seg"] == seg and c["cost"] == "零成本、無風控"][0]
        return {"all": {"cagr": c["cagr"], "mdd": c["mdd"]}, "is": {"cagr": c["is"], "mdd": None},
                "oos": {"cagr": c["oos"], "mdd": None}}

    return {
        "fx D07": (p3(fxr["D07 現行規則＋空頭抱美元利差"]["raw"]), res["fx D07 主格（原始版）"]),
        "fx D01": (p3(fxr["D01 台幣強弱濾網"]["raw"]), res["fx D01 主格（原始版）"]),
        "risk R04 CPPI QQQ": (p3(rk["R04_CPPI年度重設"]["20%k"]["bases"]["d_QQQ"]), res["risk R04 CPPI 20% on QQQ"]),
        "risk R04 CPPI 0050": (p3(rk["R04_CPPI年度重設"]["20%k"]["bases"]["a_0050"]), res["risk R04 CPPI 20% on 0050"]),
        "risk R01 VaR TQQQ": (p3(rk["R01_VaR預算"]["2.5%"]["bases"]["f2_TQQQ"]), res["risk R01 VaR 2.5% on TQQQ"]),
        "mm MM05 0050 隔夜（零成本）": (mmcell("隔夜"), res["mm MM05 0050 零成本 無風控"]["隔夜"]),
        "mm MM05 0050 盤中（零成本）": (mmcell("盤中"), res["mm MM05 0050 零成本 無風控"]["盤中"]),
        "prop L3": (p3(pr["L3 台幣升值 20日 ±0.50% ★主"]), res["prop L3 主格（套風控＋流動性）"]),
        "fund F01": (p3(fd["F01 現金水位 200MA±2% 低水位70%（主）"]), res["fund F01 主格（±2%、低水位 70%）"]),
        "quant Q02": (p3(qt), res["quant Q02 主格（進場 z2）"]),
    }


cmp_ = {}
for name, (th, me) in _theirs().items():
    row = {}
    for k in ("all", "is", "oos"):
        tc, tm = th[k]["cagr"], th[k]["mdd"]
        mc, mm_ = float(me[k]["cagr"]), float(me[k]["mdd"])
        row[k] = {"theirs": [tc, tm], "mine": [mc, mm_], "d_cagr": round(mc - tc, 2),
                  "d_mdd": None if tm is None else round(mm_ - tm, 1)}
    flag = any(abs(row[k]["d_cagr"]) > 0.3 or (row[k]["d_mdd"] is not None and abs(row[k]["d_mdd"]) > 2)
               for k in row)
    row["over_threshold"] = bool(flag)
    cmp_[name] = row
    print(f"{name:28s}", "  ".join(f"{k}: {row[k]['theirs']} vs {row[k]['mine']}" for k in ("all", "is", "oos")),
          "⚠" if flag else "")
res["對照"] = cmp_


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return o


json.dump(_clean(res), open(OUT, "w"), ensure_ascii=False, indent=1)
