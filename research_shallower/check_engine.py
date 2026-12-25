"""拿 main 12/25 修正後的正式引擎（換檔那天舊的停牌就先不買新的）核對 lib.simulate：現行規則、0050、正二一直抱，
再加兩條會碰到停牌的規則（120 日 ±2%、10 日 ±2%，修正前算錯的那兩條）。只核對已公布過的，不跑新版本。"""
import pandas as pd
from lib import *  # noqa: F403
from twswing.analysis.etf import EtfStrategy
from twswing.analysis.panel import build_panel
from twswing.sim.engine import Book, Costs, Engine, State

p = pd.read_csv(DATA / "prices.csv", dtype={"stock_id": str}); a = pd.read_csv(DATA / "corporate_actions.csv", dtype={"stock_id": str})
book = Book(build_panel(p, a)); T, A2, A1 = tw_data()
one = np.ones(len(T), bool); z = np.zeros(len(T))
cases = {"R0": r0(T), "0050": pack(z, z + 1, one), "00631L": pack(z + 1, z, one), "120日±2%": r0(T, 120), "10日±2%": r0(T, 10)}
for k, W in cases.items():
    tg = pd.Series(np.where(W[:, 0] > 0, "00631L", "0050"), index=T.index)
    row = []
    for hold in (True, False):
        eng = Engine(book, EtfStrategy(tg), Costs(), hold_buy_when_sell_blocked=hold)
        curve, tr = eng.run(State(cash=CAPITAL), None, None)
        e = pd.Series(dict(curve), dtype=float); row.append(metrics(e.pct_change().fillna(0)))
    r, t = simulate(W, A2, A1); m = metrics(r)
    print(f"{k:10s} 引擎修正後 {row[0]['cagr']:.4f}/{row[0]['mdd']:.4f}  修正前 {row[1]['cagr']:.4f}/{row[1]['mdd']:.4f}  這裡 {m['cagr']:.4f}/{m['mdd']:.4f}  成交天數 {t.sum()}  套牢 {m['underwater_days']}")
