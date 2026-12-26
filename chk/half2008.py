"""獨立檢查：一半跟規則、一半一直放 0050，走過 2008 會跌多少。只印比例，行情不存不印。
資料抓法、模擬正二的算法用 research/stress-2x 那支（stress_2x.py，跑的時候從那個分支拿）；切換、調回、跌幅自己重寫，再跟它的函式對。"""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, "chk")
import stress_2x as S
from twswing.analysis.etf import EtfRule, on_signal
from twswing.data.finmind import FinMindClient
from twswing.sim.engine import Costs
cl = FinMindClient(os.environ["FINMIND_TOKEN"], backoff_402=(10, 30, 60, 120))
tx, p50, dv = (S.fetch(cl, d, s) for d, s in (("TaiwanStockPrice", "TAIEX"), ("TaiwanStockPrice", "0050"), ("TaiwanStockDividendResult", "0050")))
rule = EtfRule(**json.load(open("config/strategy.json"))["etf_rule"]); K = Costs()
tx = tx[tx.close > 0].drop_duplicates("date").set_index("date").close.astype(float)
adj, _ = S.adjusted_0050(S.prices(p50), dv); adj = adj.loc[:S.SIM_END]; adj = adj.loc[adj.index.intersection(tx.index)]
# 規則自己重寫：站上 200 日線 2% 轉積極、跌破 2% 轉保守，中間維持
ma, on, sig = tx.rolling(200).mean(), False, {}
for d in tx.index:
    if ma[d] == ma[d]:
        on = True if tx[d] > ma[d] * 1.02 else False if tx[d] < ma[d] * .98 else on
    sig[d] = on
mine = pd.Series(sig).reindex(adj.index); theirs = on_signal(rule, tx).reindex(adj.index).fillna(False).astype(bool)
print("@@ 換檔日跟網站的函式不同的天數", int((mine != theirs).sum()), "資料", adj.index[0].date(), adj.index[-1].date())
c = K.commission_rate * K.commission_discount; BUY, SELL = (1 + K.slippage) * (1 + c), (1 - K.slippage) * (1 - c - K.etf_tax)
def run(parts, how, drag=.025, start=None, rule_on=True, debt=0.0):
    """parts：[(比重, 'rule'|'0050'|'2x')]；how：never／year（1 月第一個交易日開盤調回）／month。debt：借錢買的比例（固定金額，利率 0）"""
    a = {"0050": adj, "2x": S.synth_2x(adj, drag)}
    if start: a = {k: v.loc[start:] for k, v in a.items()}
    ix = a["0050"].index; m = mine.reindex(ix)
    want = lambda leg, i: ("2x" if m.iat[i] else "0050") if leg == "rule" else leg
    held, sh, eq = [None] * len(parts), [0.0] * len(parts), [1.0]
    for i in range(1, len(ix)):
        o = {k: v.open.iat[i] for k, v in a.items()}; tg = [want(l, i - 1) for _, l in parts]
        if held[0] is None:
            for j, (w, _) in enumerate(parts): sh[j] = w * (1 + debt) / (o[tg[j]] * BUY); held[j] = tg[j]
        else:
            for j in range(len(parts)):
                if tg[j] != held[j]: sh[j] = sh[j] * o[held[j]] * SELL / (o[tg[j]] * BUY); held[j] = tg[j]
            new = ix[i].year != ix[i - 1].year if how == "year" else (ix[i].month != ix[i - 1].month if how == "month" else False)
            if new:
                v = [s * o[h] for s, h in zip(sh, held)]; tot = sum(v)
                for j, (w, _) in enumerate(parts):
                    gap = w * tot - v[j]; sh[j] += gap / (o[held[j]] * (BUY if gap > 0 else SELL))
        eq.append(sum(s * a[h].close.iat[i] for s, h in zip(sh, held)) - debt)
    return pd.Series(eq, index=ix)
def dd(s):
    x = s / s.cummax() - 1; t = x.idxmin(); pk = s.loc[:t].idxmax(); back = s.loc[t:]; back = back[back >= s[pk]]
    return f"{x.min() * 100:.1f}%（{pk.date()}→{t.date()}，回到高點 {back.index[0].date() if len(back) else '到 2014 年底還沒'}）"
cagr = lambda s: ((s.iloc[-1] / s.iloc[0]) ** (365.25 / (s.index[-1] - s.index[0]).days) - 1) * 100
H = [(.5, "rule"), (.5, "0050")]
site, _ = S.simulate(["2x" if s else "0050" for s in theirs], {"0050": adj, "2x": S.synth_2x(adj, .025)}, K)
print("@@ 對照：它的函式算全部跟規則", dd(site), f"年化 {cagr(site):.1f}%")
for name, p, how in (("全部跟規則", [(1, "rule")], "never"), ("一直 0050", [(1, "0050")], "never"), ("一直模擬正二", [(1, "2x")], "never"), ("一半一半 每年 1 月調回", H, "year"), ("一半一半 每月調回", H, "month"), ("一半一半 都不調", H, "never")):
    s = run(p, how); print("@@", name, dd(s), f"年化 {cagr(s):.1f}%")
for drag in (0, .015, .04): print(f"@@ 一半一半每年調，正二成本 {drag:.1%}", dd(run(H, "year", drag)))
print("@@ 2007 年各月第一天才開始（一半一半每年調）最差", min((( (s := run(H, "year", start=f"2007-{k:02d}-01")).min() - 1) * 100 for k in range(1, 13))).round(1), "%（比買的那天）")
s = run([(1, "0050")], "never", start="2007-10-29", debt=.5); print("@@ 0050 借到 150%、2007-10-29 高點買：最低剩", f"{(s.min() - 1) * 100:.1f}%")
s = run([(.5, "2x"), (.5, "0050")], "never", start="2007-10-29"); print("@@ 規則轉保守卻沒換（一半正二一半 0050，2007-10-29 起）", f"{(s.min() - 1) * 100:.1f}%")
