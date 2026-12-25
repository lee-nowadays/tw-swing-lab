"""H3 讀程式發現的問題，各做一個最小重現（不碰網路、不碰正式資料庫，SQLite 都在記憶體）。只報告，不修。"""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import famH_truncation as F  # noqa: E402
import stresslib as S  # noqa: E402

from twswing.analysis.patterns import Features, signals  # noqa: E402
from twswing.data.adjust import adjust_prices  # noqa: E402
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES, Engine, State  # noqa: E402
from twswing.sim.metrics import summarize  # noqa: E402
from twswing.sim.portfolios import Context, new_state, run_portfolio  # noqa: E402

R = {}


def rep(k, v):
    R[k] = v; print("##", k, json.dumps(v, ensure_ascii=False, default=str)[:1500], flush=True)


# --- 網站資料庫沒有 delisted_on；回測用舊引擎（美股抽樣，注入 15 檔下市） ---
raw = F.us_raw(); cfg = F.cfg_for(60)
P = raw.panel(); live_like = dataclasses.replace(raw, stocks=raw.stocks.drop(columns=["delisted_on"]))
P_live = live_like.panel()
out = {}
for name, panel, fx in (("公布的回測（LEGACY）", P, LEGACY_FIXES), ("修正引擎＋有下市日（R5 登記）", P, R5_FIXES), ("網站往前跑（修正引擎、沒有下市日）", P_live, R5_FIXES)):
    c = Context(panel, cfg, fx); st = new_state("breakout", c); eng = []
    cv, tr = run_portfolio("breakout", c, st, None, None, engines_out=eng)
    out[name] = {**{k: v for k, v in summarize(cv, tr).items() if k in ("cagr", "max_drawdown", "trades", "sharpe")},
                 "下市出場": sum("下市" in t.reason for t in tr), "期末還卡著的下市股": [s for s in st[0].positions if s in P.delisted],
                 "panel.delisted 檔數": len(panel.delisted), "進場訊號數": int(signals(c.features, F.BREAKOUT).entry.to_numpy().sum())}
rep("下市與引擎版本", out)

# --- 持有中下市：挑一筆真的持有過 20 天以上的，在買進後第 10 天讓它下市 ---
c0 = Context(P, cfg, R5_FIXES); _, tr0 = run_portfolio("breakout", c0, new_state("breakout", c0), None, None)
buy = next(b for b in tr0 if b.side == "buy" and b.date > "2012" and any(s.sid == b.sid and s.side == "sell" and P.dates.get_loc(s.date) - P.dates.get_loc(b.date) > 20 for s in tr0 if s.date > b.date))
dd = P.dates[P.dates.get_loc(buy.date) + 10]
pr = raw.prices[~((raw.prices.stock_id == buy.sid) & (raw.prices.date >= dd))]; stk = raw.stocks.copy(); stk.loc[stk.stock_id == buy.sid, "delisted_on"] = dd
out = {}
for name, sk, fx in (("公布的回測（LEGACY）", stk, LEGACY_FIXES), ("修正引擎＋有下市日（R5 登記）", stk, R5_FIXES), ("網站往前跑（修正引擎、沒有下市日）", stk.drop(columns=["delisted_on"]), R5_FIXES)):
    c = Context(dataclasses.replace(raw, prices=pr, stocks=sk).panel(), cfg, fx); st = new_state("breakout", c); cv, tr = run_portfolio("breakout", c, st, None, None)
    out[name] = {"期末還在帳上": buy.sid in st[0].positions, "卡了幾個交易日": len(P.dates) - P.dates.get_loc(dd) if buy.sid in st[0].positions else 0, "全部交易筆數": sum(t.side == "sell" for t in tr), "cagr": summarize(cv)["cagr"]}
rep(f"持有中下市（{buy.sid} {dd}）", out)

# --- 成交股數沒有跟著分割還原 ---
f_raw = Features(P, universe_top_n=60); e_raw = signals(f_raw, F.BREAKOUT).entry
Q = raw.prices.copy(); sp = raw.actions[raw.actions.kind == "split"]
for r in sp.itertuples():
    k = (Q.stock_id == r.stock_id) & (Q.date < r.date); Q.loc[k, "volume"] = Q.loc[k, "volume"] * (r.before_price / r.after_price)
f_adj = Features(dataclasses.replace(raw, prices=Q).panel(), universe_top_n=60); e_adj = signals(f_adj, F.BREAKOUT).entry
n = dict(raw=0, adj=0, extra=0, miss=0); bykind = {}
for r in sp.itertuples():
    i = P.dates.get_loc(r.date); a, b = e_raw[r.stock_id].iloc[i:i + 50], e_adj[r.stock_id].iloc[i:i + 50]
    kd = "分割（股數變多）" if r.after_price < r.before_price else "合併／減資（股數變少）"; x = bykind.setdefault(kd, dict(事件=0, 現在的程式=0, 股數還原後=0, 多出來=0, 漏掉=0))
    x["事件"] += 1; x["現在的程式"] += int(a.sum()); x["股數還原後"] += int(b.sum()); x["多出來"] += int((a & ~b).sum()); x["漏掉"] += int((~a & b).sum())
rep("分割後 50 天內的突破訊號", bykind)

# --- 同一個分割記兩次（備援 FinMind 記 split、隔天重抓交易所記 reference） ---
# 這台沒有 sqlalchemy（不能裝）：用空殼讓模組 import 得進來，只呼叫不碰資料庫的函式；upsert 用「主鍵相同就覆蓋」模擬（db.py:43-49、290-302）
from unittest.mock import MagicMock  # noqa: E402

try:
    import sqlalchemy  # noqa: F401, E402
except ModuleNotFoundError:
    for m_ in ("sqlalchemy", "sqlalchemy.dialects", "sqlalchemy.engine", "requests"):
        sys.modules.setdefault(m_, MagicMock())
from twswing.web import us_daily  # noqa: E402
from twswing.web.sources import actions_from_ref  # noqa: E402

PK = ["stock_id", "date", "kind"]
CA = pd.read_csv(S.DATA / "corporate_actions.csv", dtype={"stock_id": str}).set_index(["stock_id", "date"])
B4, AF = CA.loc[("00631L", "2026-03-31"), ["before_price", "after_price"]].astype(float); DB, DA = CA.loc[("0050", "2026-07-21"), ["before_price", "after_price"]].astype(float)  # 數字只在執行時讀，不寫進檔案
a1 = pd.DataFrame([dict(stock_id="00631L", date="2026-03-31", kind="split", before_price=B4, after_price=AF)])
q = pd.DataFrame([dict(stock_id="00631L", date="2026-03-31", close=AF * .96, ref_price=AF)])
a3 = actions_from_ref(q, {"00631L": ("2026-03-30", B4)}, "2026-03-30")
acts = pd.concat([a1, a3]).drop_duplicates(PK, keep="last")
px = pd.DataFrame([dict(stock_id="00631L", date="2026-03-24", open=B4, high=B4, low=B4, close=B4), dict(stock_id="00631L", date="2026-03-31", open=AF, high=AF, low=AF * .95, close=AF * .96)])
rep("同一分割兩種 kind", {"資料庫列數": len(acts), "kinds": acts.kind.tolist(), "分割前還原價 ÷ 參考價（正確 1）": float(adjust_prices(px, acts).adj_close.iloc[0] / AF)})
b = S.tw_book(); i = b.index["2026-03-31"]; eng = Engine(b, None, actions={"2026-03-31": [(r.stock_id, r.kind, r.before_price, r.after_price) for r in acts.itertuples()]})
from twswing.sim.engine import Position  # noqa: E402
st = State(cash=0, positions={"00631L": Position("00631L", 1000, 400.0, "2026-01-05")}); eng.apply_actions(i, st, [])
rep("模擬帳戶同一天套兩次分割：1,000 股變成（正確約 22,003）", st.positions["00631L"].shares)

# --- 美股：QQQ 以後如果分割，資料庫只重抓最近 10 天 ---
u = pd.read_csv(S.DATA / "etf.csv.gz"); u = u[(u.ticker == "QQQ") & (u.date <= "2026-07-31")].tail(500)  # 取規則還在持有的時候
rows = u.assign(stock_id="QQQ")[["stock_id", "date", "open", "high", "low", "close", "adj_close", "volume"]]
wide = lambda x: x.pivot(index="date", columns="stock_id", values="close").sort_index()  # noqa: E731 同 us_daily.closes
before = us_daily.compute(wide(rows))[-1]
new = rows.tail(9).copy(); new[["open", "high", "low", "close", "adj_close"]] /= 2  # 2 拆 1：重抓的最近幾天是分割後價格
after = us_daily.compute(wide(pd.concat([rows, new]).drop_duplicates(["stock_id", "date"], keep="last")))[-1]
rep("QQQ 假設 2 拆 1", {"最後一天": before["date"], "分割前算的": [before["on"], before["detail"]["dist"]], "混了新舊價之後": [after["on"], after["detail"]["dist"]]})

# --- ETF 鎖漲跌停時引擎照樣成交 ---
P0 = S.tw_panel(); d0 = "2025-04-07"; i = list(P0.dates).index(d0); tg = pd.Series("00631L", index=P0.dates); tg.iloc[i - 1:] = "0050"
cv, tr = S.run_engine(tg, "2025-03-03", "2025-04-30")
rep("ETF 鎖跌停照賣", [(t.date, t.sid, t.side) for t in tr if t.date == d0] + [f"那天 00631L 高＝低＝收：{bool(P0.high['00631L'][d0] == P0.low['00631L'][d0])}"])

# --- 存託憑證：新股票沒有產業別 ---
from twswing.universe import is_common_stock  # noqa: E402

rep("存託憑證判斷", {"有產業別": is_common_stock("9105", "存託憑證", "泰金寶-DR"), "網站新股（industry=None）": is_common_stock("9105", None, "泰金寶-DR")})
# --- 除權息表第一次抓失敗、第二次抓到：同一次除息記成 reference＋dividend ---
q2 = pd.DataFrame([dict(stock_id="0050", date="2026-07-21", close=DA, ref_price=DA)])
two = pd.concat([actions_from_ref(q2, {"0050": ("2026-07-20", DB)}, "2026-07-20"), pd.DataFrame([dict(stock_id="0050", date="2026-07-21", kind="dividend", before_price=DB, after_price=DA)])]).drop_duplicates(PK, keep="last")
st = State(cash=0, positions={"0050": Position("0050", 1000, 90.0, "2026-01-05")}); Engine(b, None, actions={"2026-07-21": [(r.stock_id, r.kind, r.before_price, r.after_price) for r in two.itertuples()]}).apply_actions(b.index["2026-07-21"], st, [])
rep("同一次除息兩種 kind：入帳是正確金額的幾倍", {"列數": len(two), "倍數": round(st.cash / (1000 * (DB - DA)), 3)})
(F.OUT / "h3.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str))
