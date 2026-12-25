"""D 族：成本與摩擦（登記檔 4.D）。執行：python research_stress/famD_costs.py → out/famD.json

做法（看結果前定的）：
- 每一格的成本同時套在：規則、0050 一直抱、00631L 一直抱、同曝險固定比例（每月再平衡）。誰有交易誰付。
- 固定比例也付第一次買進的成本（stresslib.mix_curve 沒扣，所以這裡自己寫 mix()，另外跟它對過）。
- 三段期間：全期、2015–21、2022–26。D1–D3、D5 是連續跑再切；D4 有絕對金額，每段都用全新本金重跑。
- 固定比例的比例 = 規則在那一段實際拿 00631L 的天數比例（換手日不受成本影響，所以每格一樣）。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

import stresslib as S

OUT = Path(__file__).parent / "out" / "famD.json"
PER = {"full": (None, None), "2015-21": S.IS, "2022-26": S.OOS}
P, AS = S.tw_panel(), S.tw_assets()
L, C, T = AS["00631L"], AS["0050"], AS["TAIEX"]
ON = S.on_signal(S.LIVE, P.market).to_numpy(bool)
IDX = pd.Index(L.index.astype(str))
DATES = pd.to_datetime(IDX)
HELD = S.switch_curve(ON, L, C)["held"]
W = {k: float((S.cut(HELD, *v).iloc[1:] == 1).mean()) for k, v in PER.items()}
MONTH, YEAR = IDX.str[:7].to_numpy(), IDX.str[:4].to_numpy()


# ---------- 模擬（每檔 ETF 的買、賣成本分開給） ----------
class Cost:
    """每邊比例成本。prem = 正二折溢價不利（買貴、賣便宜），只加在 00631L。"""
    def __init__(self, slip=0.001, disc=0.6, prem=0.0, tax=0.001):
        b, s = S.side_costs(disc, slip, tax)
        self.bL, self.sL = (1 + b) * (1 + prem) - 1, 1 - (1 - s) * (1 - prem)
        self.bC, self.sC = b, s


def rule(cost: Cost, A=L, B=C, on=ON, held=None):
    """held 可直接指定每天收盤拿什麼（1=A、0=B、-1=空手）；沒給就用訊號隔天開盤。"""
    n = len(A)
    ao, ac, bo, bc = (x.to_numpy(float) for x in (A["open"], A["close"], B["open"], B["close"]))
    if held is None:
        held = np.full(n, -1)
        for i in range(1, n):
            can = not (np.isnan(ao[i]) or np.isnan(bo[i]))
            held[i] = int(on[i - 1]) if can else held[i - 1]
    g = np.ones(n)
    for i in range(1, n):
        p, h = held[i - 1], held[i]
        if p == h:
            g[i] = 1.0 if h < 0 else (ac[i] / ac[i - 1] if h == 1 else bc[i] / bc[i - 1])
            continue
        x = 1.0
        if p == 1:
            x *= ao[i] / ac[i - 1] * (1 - cost.sL)
        elif p == 0:
            x *= bo[i] / bc[i - 1] * (1 - cost.sC)
        if h == 1:
            x *= ac[i] / ao[i] / (1 + cost.bL)
        elif h == 0:
            x *= bc[i] / bo[i] / (1 + cost.bC)
        g[i] = x
    return pd.Series(g - 1, index=A.index)


def hold(cost: Cost, which, A):
    h = np.r_[-1, np.ones(len(A) - 1, int)]
    if which == "C":  # 0050：用 0050 的成本
        c = Cost.__new__(Cost); c.bL, c.sL, c.bC, c.sC = cost.bC, cost.sC, cost.bC, cost.sC
        return rule(c, A, A, held=h)
    return rule(cost, A, A, held=h)


def mix(w, cost: Cost, A=L, B=C, reb="M"):
    """第 1 天開盤買進（付成本），之後每月／每年最後一個交易日收盤調回 w；reb=None 不再平衡。"""
    ac, bc, ao, bo = (x.to_numpy(float) for x in (A["close"], B["close"], A["open"], B["open"]))
    key = {"M": MONTH, "Y": YEAR, None: None}[reb]
    va, vb = w / (1 + cost.bL) * ac[1] / ao[1], (1 - w) / (1 + cost.bC) * bc[1] / bo[1]
    v = np.empty(len(ac)); v[0] = 1.0; v[1] = va + vb
    for i in range(2, len(ac)):
        va *= ac[i] / ac[i - 1]; vb *= bc[i] / bc[i - 1]
        if key is not None and i + 1 < len(ac) and key[i + 1] != key[i]:
            tot = va + vb; d = va - w * tot
            tot -= d * (cost.sL + cost.bC) if d > 0 else -d * (cost.bL + cost.sC)
            va, vb = w * tot, (1 - w) * tot
        v[i] = va + vb
    return pd.Series(np.r_[0.0, v[1:] / v[:-1] - 1], index=A.index)


def with_drag(A, d):
    """每年多扣 d（日曆天攤提，誰隔夜抱著誰付）。"""
    f = (1 - d) ** ((DATES - DATES[0]).days.to_numpy() / 365.25)
    return pd.DataFrame({"open": A["open"] * np.r_[1.0, f[:-1]], "close": A["close"] * f}, index=A.index)


ACT = pd.read_csv(S.DATA / "corporate_actions.csv", dtype={"stock_id": str})
DIV = ACT[(ACT.stock_id == "0050") & (ACT.kind == "dividend") & (ACT.date >= IDX[0]) & (ACT.date <= IDX[-1])]


def with_div_tax(B, x_by_date):
    """除息日起 0050 淨值乘 1 − x·D/除息前收盤（每筆股利被扣 x，其餘照舊除息日再投資）。"""
    g = np.ones(len(B))
    for d, b, a in zip(DIV.date, DIV.before_price, DIV.after_price):
        x = x_by_date(d) if callable(x_by_date) else x_by_date
        g[np.searchsorted(IDX, d):] *= 1 - x * (b - a) / b
    return pd.DataFrame({"open": B["open"] * g, "close": B["close"] * g}, index=B.index)


# ---------- 一格 ----------
KEEP = ("cagr", "mdd", "sharpe", "vol")


def slim(m):
    return {k: round(m[k], 5) for k in KEEP}


def cell(name, cost=None, A=L, B=C, mix_cost=None):
    cost = cost or Cost()
    R, H0, H2 = rule(cost, A, B), hold(cost, "C", B), hold(cost, "L", A)
    out = {"cell": name}
    for k, per in PER.items():
        m, b, l2 = (S.metrics(S.cut(x, *per)) for x in (R, H0, H2))
        mx = S.metrics(S.cut(mix(W[k], mix_cost or cost, A, B), *per))
        my = S.metrics(S.cut(mix(W[k], mix_cost or cost, A, B, "Y"), *per))
        f = S.fails(m, b, mx)
        out[k] = {"rule": slim(m), "0050": slim(b), "00631L": slim(l2), "mix": slim(mx), "mix_yearly": slim(my), "fails": f,
                  "F4_vs_yearly_mix": bool(m["cagr"] <= my["cagr"]), "rule_le_hold2x": bool(m["cagr"] <= l2["cagr"])}
    return out


# ---------- D4：正式引擎（整數股、最低手續費、零股加收） ----------
def period_start(per):
    """每段都從「那段第一天的前一個交易日收盤」決定，第一天開盤買（跟切片的起點一致）；全期從資料第一天。"""
    return None if per[0] is None or per[0] <= IDX[0] else IDX[np.searchsorted(IDX, per[0]) - 1]


def eng(targets, costs, cap, per):
    eq, tr = S.run_engine(pd.Series(targets, index=L.index), period_start(per), per[1], costs, cap)
    return eq.pct_change(), tr


def int_mix(w, costs, cap, per, reb="M"):
    """整數股的固定比例：月底（年底）收盤決定、隔天開盤調；手續費、最低 20 元、零股加收都走正式的 Costs。"""
    bk = S.tw_book(); lo = 0 if period_start(per) is None else bk.index[period_start(per)]
    hi = len(IDX) if per[1] is None else int(np.searchsorted(IDX, per[1], side="right"))
    key = None if reb is None else (MONTH if reb == "M" else YEAR)
    sh = {"00631L": 0, "0050": 0}; cash = float(cap); eq = [cash]; slip = costs.slippage

    def fee(i, s, n, px, sell):
        fc = bk.real_factor(i, s)
        return costs.trade_commission(n, px, fc) + costs.odd_lot(n, px, fc) + (costs.tax(s, n * px) if sell else 0)
    todo = True
    for i in range(lo + 1, hi):
        op = {s: bk.px(bk.open, i, s) for s in sh}
        if todo and not any(math.isnan(v) for v in op.values()):
            tot = cash + sum(sh[s] * op[s] for s in sh)
            diff = {s: (w if s == "00631L" else 1 - w) * tot - sh[s] * op[s] for s in sh}
            for s in sorted(sh, key=diff.get):  # 先賣後買
                n = int(abs(diff[s]) / op[s])
                if n == 0:
                    continue
                if diff[s] < 0:
                    px = op[s] * (1 - slip); sh[s] -= n; cash += n * px - fee(i, s, n, px, True)
                else:
                    px = op[s] * (1 + slip)
                    n = min(n, int(cash / px))
                    while n > 0 and n * px + fee(i, s, n, px, False) > cash:
                        n -= max(1, int((n * px + fee(i, s, n, px, False) - cash) / px))
                    if n > 0:
                        cash -= n * px + fee(i, s, n, px, False); sh[s] += n
            todo = False
        eq.append(cash + sum(sh[s] * bk.px(bk.close_ffill, i, s) for s in sh))
        if key is not None and i + 1 < hi and key[i + 1] != key[i]:
            todo = True
    return pd.Series(eq, index=L.index[lo:hi]).pct_change()


TARGET = {"rule": S.target_assets(S.LIVE, P.market).to_numpy(), "0050": np.full(len(L), "0050"),
          "00631L": np.full(len(L), "00631L")}


def cell_cap(cap, costs):
    out = {"cell": f"{cap:g}"}
    for k, per in PER.items():
        m = {}
        for s, t in TARGET.items():
            r, tr = eng(t, costs, cap, per); m[s] = S.metrics(r)
            if s == "rule":
                fees = sum(t.fee for t in tr); first = tr[0].fee
        mx = {q or "none": S.metrics(int_mix(W[k], costs, cap, per, q)) for q in ("M", "Y", None)}
        out[k] = {**{s: slim(v) for s, v in m.items()}, "mix": slim(mx["M"]), "mix_yearly": slim(mx["Y"]),
                  "mix_no_rebalance": slim(mx["none"]), "fails": S.fails(m["rule"], m["0050"], mx["M"]),
                  "F4_vs_yearly_mix": bool(m["rule"]["cagr"] <= mx["Y"]["cagr"]),
                  "rule_le_hold2x": bool(m["rule"]["cagr"] <= m["00631L"]["cagr"]),
                  "rule_fees_over_capital": round(fees / cap, 4), "first_buy_fee_pct": round(first / cap, 5)}
    return out


# ---------- D6：損益兩平 ----------
def bisect(f, lo, hi, tol=1e-6):
    a, b = f(lo), f(hi)
    if np.sign(a) == np.sign(b):
        return None
    while hi - lo > tol:
        mid = (lo + hi) / 2
        if np.sign(f(mid)) == np.sign(a):
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def setup(kind, x, B=C):
    """回傳 (cost, A)。x = 這一種成本的大小，其他維持基本值。"""
    if kind == "slippage":
        return Cost(slip=x), L
    if kind == "drag":
        return Cost(), with_drag(L, x)
    return Cost(prem=x), L


def gap(kind, x, vs, per, what="cagr"):
    c, A = setup(kind, x); q = PER[per]
    m = S.metrics(S.cut(rule(c, A), *q))
    b = {"0050": lambda: hold(c, "C", C), "00631L": lambda: hold(c, "L", A), "mix": lambda: mix(W[per], c, A),
         "mix_yearly": lambda: mix(W[per], c, A, reb="Y"),
         # 對手不付這項成本（只有規則付）：交易成本裡最嚴的比法
         "mix_basecost": lambda: mix(W[per], Cost(), A), "00631L_basecost": lambda: hold(Cost(), "L", A)}[vs]()
    return m[what] - S.metrics(S.cut(b, *q))[what]


def breakevens():
    hi = {"slippage": 0.30, "drag": 0.40, "premium": 0.30}; lo = {"slippage": 0.0, "drag": -0.10, "premium": 0.0}
    out = {}
    for kind in hi:
        for per in PER:
            row = {}
            for vs in ("0050", "mix", "mix_yearly", "00631L", "mix_basecost", "00631L_basecost"):
                if kind == "drag" and vs.endswith("basecost"):
                    continue
                g0 = gap(kind, 0.0, vs, per)
                x = bisect(lambda z: gap(kind, z, vs, per), lo[kind], hi[kind])
                row[vs] = {"gap_at_zero": round(g0, 5), "breakeven": None if x is None else round(x, 5)}
            row["0050_sharpe"] = bisect(lambda z: gap(kind, z, "0050", per, "sharpe"), lo[kind], hi[kind])
            out[f"{kind}|{per}"] = row
    return out


# ---------- D2 的依據：正二實際 vs 2 倍 ----------
def tracking():
    rl = L["close"].pct_change().to_numpy()
    out = {}
    raw = pd.read_csv(S.DATA / "prices.csv", dtype={"stock_id": str})
    rawc = raw[raw.stock_id == "0050"].set_index("date").close.reindex(IDX).ffill()
    split = ACT[(ACT.stock_id == "0050") & (ACT.kind == "split")]
    pr = rawc.pct_change().to_numpy().copy()  # 0050 不含息
    for d, b, a in zip(split.date, split.before_price, split.after_price):
        i = np.searchsorted(IDX, d); pr[i] = rawc.iloc[i] / (rawc.iloc[i - 1] * a / b) - 1
    ref = {"0050_total_return": C["close"].pct_change().to_numpy(), "0050_price_only": pr, "TAIEX_price": T["close"].pct_change().to_numpy()}
    # 0050、00631L 停牌日收盤往前補，累積報酬沒問題，但那幾天的逐日比較沒意義 → 有一邊停牌（含復牌日）的合併成一段算
    bad = L["open"].isna().to_numpy() | C["open"].isna().to_numpy()
    use = ~(bad | np.r_[False, bad[:-1]]); use[0] = False
    yrs = (DATES[-1] - DATES[0]).days / 365.25
    for k, r in ref.items():
        x, y = r[use], rl[use]
        lg = np.log1p(y) - np.log1p(2 * x)
        beta, alpha = np.polyfit(x, y, 1)
        te = (y - 2 * x)
        o = {"days": int(use.sum()), "annual_gap_log": lg.sum() / use.sum() * 250, "beta": beta, "alpha_x250": alpha * 250,
             "corr": np.corrcoef(x, y)[0, 1], "daily_te": te.std(), "annual_te": te.std() * math.sqrt(250),
             "te_autocorr1": float(np.corrcoef(te[1:], te[:-1])[0, 1]), "abs_dev_p99": float(np.quantile(abs(te), .99)),
             "abs_dev_max": float(abs(te).max()), "days_dev_gt_1pct": int((abs(te) > .01).sum())}
        by = {}
        for yv in np.unique(YEAR):
            q = use & (YEAR == yv)
            z = np.log1p(rl[q]) - np.log1p(2 * r[q])
            by[yv] = {"gap": round(float(np.expm1(z.sum())), 4), "days": int(q.sum())}
        o = {a: round(float(b), 5) if a != "days" else b for a, b in o.items()}
        # 粗略標準誤：年資料（完整年份）
        full = [math.log1p(v["gap"]) for v in by.values()]
        o["year_gap_sd"] = round(float(np.std(full, ddof=1)), 4); o["year_gap_se_mean"] = round(float(np.std(full, ddof=1) / math.sqrt(len(full))), 4)
        # 持有正二的日子 vs 拿 0050 的日子
        h = HELD.to_numpy()
        for nm, v in (("while_on", 1), ("while_off", 0)):
            q = use & (np.r_[-1, h[:-1]] == v)
            o[f"annual_gap_{nm}"] = round(float((np.log1p(rl[q]) - np.log1p(2 * r[q])).sum() / q.sum() * 250), 5)
        o["by_year"] = by
        out[k] = o
    # 逆價差／股利點數：TAIEX 不含息，正二若把期貨逆價差賺到手，會比 2 倍加權多出約 2 × 殖利率。用 0050 殖利率近似（加權殖利率讀不到）
    yld = {y: float(sum((b - a) / b for d, b, a in zip(DIV.date, DIV.before_price, DIV.after_price) if d[:4] == y)) for y in np.unique(YEAR)}
    tx = out["TAIEX_price"]["by_year"]
    net = {y: math.log1p(tx[y]["gap"]) - 2 * yld[y] for y in yld}
    grp = {"2015-22": [y for y in yld if y < "2023"], "2023-26": [y for y in yld if y >= "2023"], "all": list(yld)}
    out["carry_vs_2xTAIEX"] = {"0050_yield": {y: round(v, 4) for y, v in yld.items()}, "net_after_2x_yield": {y: round(v, 4) for y, v in net.items()},
        "avg_log_gap": {k: round(sum(math.log1p(tx[y]["gap"]) for y in v) / (sum(tx[y]["days"] for y in v) / 250), 4) for k, v in grp.items()},
        "avg_2x_yield": {k: round(2 * sum(yld[y] for y in v) / (sum(tx[y]["days"] for y in v) / 250), 4) for k, v in grp.items()}}
    # 成交那天開盤：00631L 開盤漲幅 vs 0050 開盤漲幅的 2 倍 → 開盤價偏離的規模
    ol, oc = L["open"].to_numpy(), C["open"].to_numpy(); cl, cc = L["close"].to_numpy(), C["close"].to_numpy()
    dev = np.full(len(IDX), np.nan)
    dev[1:] = (ol[1:] / cl[:-1]) / (1 + 2 * (oc[1:] / cc[:-1] - 1)) - 1
    dev[~use] = np.nan
    tr = np.flatnonzero((HELD.to_numpy()[1:] != HELD.to_numpy()[:-1]) & (HELD.to_numpy()[:-1] >= 0)) + 1
    buy = np.array([dev[i] if HELD.iloc[i] == 1 else -dev[i] for i in tr])  # 正 = 對規則不利
    out["open_deviation_vs_2x0050"] = {"abs_median_all_days": round(float(np.nanmedian(abs(dev))), 5), "abs_p95": round(float(np.nanquantile(abs(dev), .95)), 5),
        "abs_p99": round(float(np.nanquantile(abs(dev), .99)), 5), "abs_max": round(float(np.nanmax(abs(dev))), 5),
        "switch_days": len(tr), "adverse_mean": round(float(np.nanmean(buy)), 5), "adverse_worst": round(float(np.nanmax(buy)), 5),
        "adverse_best": round(float(np.nanmin(buy)), 5), "abs_median_switch": round(float(np.nanmedian(abs(buy))), 5)}
    # 換手日流動性
    t = P.turnover["00631L"].to_numpy()[tr]
    out["switch_day_turnover_00631L_mntd"] = {"min": round(float(t.min() / 1e6)), "median": round(float(np.median(t) / 1e6)), "max": round(float(t.max() / 1e6))}
    return out


def synth(k):
    """把 00631L 換成「每天 2 倍 0050 含息 − 每年 k」。盤中開盤用 2 倍跳空。"""
    c, o = C["close"], C["open"]; r = 2 * c.pct_change().fillna(0)
    days = np.r_[0, np.diff(DATES).astype("timedelta64[D]").astype(int)]
    g = (1 + r) * (1 - k) ** (days / 365.25)
    lc = 100 * g.cumprod(); lo = lc.shift(1) * (1 + 2 * (o / c.shift(1) - 1))
    return pd.DataFrame({"open": lo, "close": lc}, index=L.index)


# ---------- 主程式 ----------
def summarize(cells):
    g = {}
    for per in PER:
        for f in ("F1_return", "F2_sharpe", "F3_crash", "F4_timing"):
            n = sum(c[per]["fails"][f] for c in cells)
            g.setdefault(per, {})[f] = {"failed": n, "total": len(cells), "share": round(n / len(cells), 3), "grade": S.grade(n / len(cells))}
    return g


def main():
    res = {"weights": {k: round(v, 4) for k, v in W.items()}, "base": cell("base"), "families": {}, "extra": {}}
    F = res["families"]
    F["D1"] = [cell(f"slip{s:g}|disc{d:g}", Cost(slip=s, disc=d)) for s in (0, .0005, .001, .002, .003, .005, .01, .02) for d in (.28, .6, 1.0)]
    F["D2"] = [cell(f"drag{d:g}", A=with_drag(L, d)) for d in (0, .01, .02, .03, .05, .08)]
    F["D3"] = [cell(f"prem{p:g}", Cost(prem=p)) for p in (0, .005, .01, .02, .03)]
    F["D4"] = [cell_cap(c, S.Costs(odd_lot_extra=.002)) for c in (10_000, 50_000, 100_000, 500_000, 5_000_000)]
    F["D5"] = [cell(f"tax{x:g}+nhi", B=with_div_tax(C, x + .0211)) for x in (0, .05, .12, .20, .30)]
    allc = [c for v in F.values() for c in v]
    res["grades"] = {k: summarize(v) for k, v in {**F, "D_all": allc}.items()}
    res["rule_le_hold_00631L"] = {k: {per: f"{sum(c[per]['rule_le_hold2x'] for c in v)}/{len(v)}" for per in PER} for k, v in {**F, "D_all": allc}.items()}
    # R0（基本成本）在全部格子裡的百分位、最差一格
    res["position"] = {}
    for per in PER:
        v = np.array([c[per]["rule"]["cagr"] for c in allc]); b = res["base"][per]["rule"]["cagr"]
        ex = np.array([c[per]["rule"]["cagr"] - c[per]["0050"]["cagr"] for c in allc])
        i, j = int(v.argmin()), int(ex.argmin())
        res["position"][per] = {"R0_pct_rank_cagr": round(float((v < b - 1e-9).mean()), 3), "median": round(float(np.median(v)), 4),
            "worst_cagr": [allc[i]["cell"], round(float(v[i]), 4)], "worst_excess": [allc[j]["cell"], round(float(ex[j]), 4)]}
    res["D6"] = breakevens()
    X = res["extra"]
    X["tracking"] = tracking()
    X["synthetic_2x0050TR"] = [cell(f"synth_carry{k:g}", A=synth(k)) for k in (-.05, -.025, 0, .01, .025, .04, .06, .08)]
    # 如果 2015–22 的隱含持有成本也像 2023–26 那麼差：只對 2023 以前補扣兩段平均的差（事後想到的情境）
    g = X["tracking"]["carry_vs_2xTAIEX"]["avg_log_gap"]; k = 1 - math.exp(g["2023-26"] - g["2015-22"])
    f = (1 - k) ** (np.minimum((DATES - DATES[0]).days, (pd.Timestamp("2022-12-31") - DATES[0]).days).to_numpy() / 365.25)
    X["carry_like_2023_26_all_along"] = {"extra_drag_before_2023": round(k, 4), **cell("carry2023", A=pd.DataFrame({"open": L["open"] * np.r_[1.0, f[:-1]], "close": L["close"] * f}))}
    X["D3_mix_pays_no_premium"] = [cell(f"prem{p:g}", Cost(prem=p), mix_cost=Cost()) for p in (.005, .01, .02, .03)]
    X["D4_discount"] = {f"disc{d}": [cell_cap(c, S.Costs(odd_lot_extra=.002, commission_discount=d)) for c in (10_000, 100_000, 500_000)] for d in (.28, 1.0)}
    X["D4_min1"] = [cell_cap(c, S.Costs(odd_lot_extra=.002, min_commission=1)) for c in (10_000, 50_000)]
    X["D4_separate_orders"] = [cell_cap(c, S.Costs(odd_lot_extra=.002, odd_lot_separate_order=True)) for c in (10_000, 100_000, 500_000)]
    X["D5_no_nhi"] = [cell(f"tax{x:g}", B=with_div_tax(C, x)) for x in (0, .05, .12, .20, .30)]
    X["combined"] = [cell(f"slip{s:g}|drag{d:g}|prem{p:g}|tax{x:g}", Cost(slip=s, prem=p), with_drag(L, d), with_div_tax(C, x))
                     for s, d, p, x in ((.002, .02, .005, .05), (.003, .03, .01, .12), (.005, .05, .02, .20))]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float))


if __name__ == "__main__":
    main()
