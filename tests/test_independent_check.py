"""獨立檢查（12/26）：不用網站的回測程式，自己從行情檔重算風險線引用的數字。只印比例，不印行情。這個分支不合併。"""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

D = Path(__file__).resolve().parents[1] / "data" / "market"
FEE, TAX, SLIP = 0.001425 * 0.6, 0.001, 0.001


def adj(px, ac, sid):
    p = px[px.stock_id == sid].sort_values("date").set_index("date")
    f = pd.Series(1.0, index=p.index)
    for r in ac[ac.stock_id == sid].itertuples():
        f[f.index < r.date] *= r.after_price / r.before_price
    return p.open * f, p.close * f


def dd(s):
    return float((s / s.cummax() - 1).min())


def cagr(s):
    return float((s.iloc[-1] / s.iloc[0]) ** (365.25 / (pd.Timestamp(s.index[-1]) - pd.Timestamp(s.index[0])).days) - 1)


def under(s):
    peak, at, worst = -1, None, 0
    for d, v in s.items():
        if v >= peak:
            peak, at = v, d
        worst = max(worst, (pd.Timestamp(d) - pd.Timestamp(at)).days)
    return worst


@pytest.mark.skipif(not (D / "prices.csv").exists(), reason="沒有行情檔")
def test_recompute(capsys):
    px = pd.read_csv(D / "prices.csv", dtype={"stock_id": str})
    ac = pd.read_csv(D / "corporate_actions.csv", dtype={"stock_id": str})
    t = px[px.stock_id == "TAIEX"].sort_values("date").set_index("date").close
    o1, c1 = adj(px, ac, "0050")
    o2, c2 = adj(px, ac, "00631L")
    ma = t.rolling(200).mean()
    on, sig = False, {}
    for d in t.index:
        if not np.isnan(ma[d]):
            on = True if t[d] > ma[d] * 1.02 else False if t[d] < ma[d] * 0.98 else on
        sig[d] = on
    days = [d for d in t.index if d >= "2015-01-01" and d in c1.index and d in c2.index]
    # 每天的報酬：規則那份（訊號隔天開盤換）、0050 那份
    rule, base, hold = [1.0], [1.0], None
    prev = None
    for d in days:
        want = sig[t.index[t.index.get_loc(d) - 1]]
        if prev is None:
            hold = want
            rule[0] = 1 - FEE - SLIP
        else:
            if want != hold:
                a, b = (o1, c1) if hold is False else (o2, c2), (o2, c2) if want else (o1, c1)
                x = a[0][d] / a[1][prev] * (1 - FEE - SLIP - TAX) * (1 - FEE - SLIP) * b[1][d] / b[0][d]
                hold = want
            else:
                x = (c2 if hold else c1)[d] / (c2 if hold else c1)[prev]
            rule.append(rule[-1] * x)
            base.append(base[-1] * c1[d] / c1[prev])
        prev = d
    R, B = pd.Series(rule, index=days), pd.Series(base, index=days)

    def mix(w, other):
        a, b, out = w, 1 - w, []
        for i, d in enumerate(days):
            if i:
                a *= R[d] / R[days[i - 1]]
                b *= other[d] / other[days[i - 1]]
                if d[:4] != days[i - 1][:4]:
                    a, b = (a + b) * w, (a + b) * (1 - w)
            out.append(a + b)
        return pd.Series(out, index=days)

    cash = pd.Series(1.0, index=days)
    say = []
    for n, s in (("全部跟規則", R), ("一半規則一半0050", mix(.5, B)), ("0050", B), ("規則75%現金25%", mix(.75, cash))):
        top = s.idxmax() if dd(s[s.index >= "2026-01-01"]) == dd(s) else None
        say.append(f"{n}: 年化 {cagr(s):.1%} 最大跌幅 {dd(s):.1%} 低點 {(s / s.cummax() - 1).idxmin()} 最久 {under(s)} 天 高點 {top} 資料到 {days[-1]}")
    # 行情檔停在 12/16；用 12/24 公開收盤（0050 89.25、00631L 23.46）接上去，還有沒有更深
    f1, f2 = 89.25 / px[(px.stock_id == "0050")].sort_values("date").close.iloc[-1], 23.46 / px[(px.stock_id == "00631L")].sort_values("date").close.iloc[-1]
    say.append(f"12/16→12/24：0050 {f1 - 1:.1%}、00631L {f2 - 1:.1%}")
    say.append(f"0050 自己從最高到 12/16 {(B / B.cummax() - 1).iloc[-1]:.1%}、00631L {(c2[days] / c2[days].cummax() - 1).min():.1%}")
    # 同樣是「曝險 150%」，用信貸買 1 倍的股票（股 150、欠 50、淨 100），規則從積極翻保守也不動
    flat = lambda k: min(((k * (B[days[i:i + 252]] / B[days[i]]) + 1 - k).min() - 1) for i in range(0, len(days) - 60, 5))  # noqa: E731
    up = [i for i in range(0, len(days) - 60, 5) if sig[days[i]]]
    for k in (1.0, 1.5):
        say.append(f"借錢買 0050、曝險剛好 {k:.0%}、之後不動，一年內淨資產最多比買的那天少 {-flat(k):.1%}")
    peak = lambda k: min(dd(k * (B[days[i:i + 252]] / B[days[i]]) + 1 - k) for i in up)  # noqa: E731
    say.append(f"同上 150%、從積極那天開始、一年內從高點算 {peak(1.5):.1%}")
    H = mix(.5, B)
    say.append(f"一半一半（沒借錢）同樣算法：從積極那天開始、一年內從高點算 {min(dd(H[days[i:i + 252]]) for i in up):.1%}")
    # 150% 由正二＋0050 組成，但規則翻保守時沒有換（使用者現在的樣子）
    S = lambda i: .5 * c2[days[i:i + 252]] / c2[days[i]] + .5 * c1[days[i:i + 252]] / c1[days[i]]  # noqa: E731
    say.append(f"一半正二一半 0050、翻保守也不換：從積極那天開始、一年內從高點算 {min(dd(S(i)) for i in up):.1%}")
    # 有信貸、曝險照線走（保守 100%、積極 150%，每天調到剛好），利息 3%：淨資產
    for debt in (0, .5, 1.0):
        net, L, out = 1.0, debt, []
        for i in range(1, len(days)):
            k = 1.5 if sig[days[i - 1]] else 1.0
            r1, r2 = c1[days[i]] / c1[days[i - 1]] - 1, c2[days[i]] / c2[days[i - 1]] - 1
            r = r1 if k == 1 else .5 * r1 + .5 * r2
            net = net * (1 + r) - L * .03 / 245
            out.append(net)
        s = pd.Series(out, index=days[1:])
        say.append(f"每天調到剛好在線上、欠 {debt:.0%}：最大跌幅 {dd(s):.1%}")
    with capsys.disabled():
        print("\n@@ " + "\n@@ ".join(say))
