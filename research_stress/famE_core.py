"""E 族共用：向量化換檔模擬（跟 stresslib.switch_curve 逐日核對過）、期間、評分。"""
import json, os, sys
os.environ.setdefault("OMP_NUM_THREADS", "1")
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import stresslib as S

OUT = Path(__file__).parent / "out"
SCR = Path("/home/claude/scratch/famE"); SCR.mkdir(parents=True, exist_ok=True)
PER = {"全期": (None, None), "2015-21": S.IS, "2022-26": S.OOS}
AS = S.tw_assets(); L, Z, M = AS["00631L"], AS["0050"], AS["TAIEX"]
IDX = pd.Index(M.index.astype(str)); N = len(IDX)
ON = S.on_signal(S.LIVE, M["close"]).to_numpy(bool)
BUY, SELL = S.side_costs()


def day_arrays(A, B, buy=BUY, sell=SELL):
    """每天四種成長倍數：續抱 A、續抱 B、B→A、A→B（開盤換），和兩邊都有開盤價的旗標。"""
    ao, ac, bo, bc = (x.to_numpy(float) for x in (A.open, A.close, B.open, B.close))
    n = len(ac); aa, bb, ba, ab = (np.ones(n) for _ in range(4))
    aa[1:] = ac[1:] / ac[:-1]; bb[1:] = bc[1:] / bc[:-1]
    ba[1:] = bo[1:] / bc[:-1] * (1 - sell) * ac[1:] / ao[1:] / (1 + buy)
    ab[1:] = ao[1:] / ac[:-1] * (1 - sell) * bc[1:] / bo[1:] / (1 + buy)
    ina, inb = ac / ao / (1 + buy), bc / bo / (1 + buy)
    ok = ~(np.isnan(ao) | np.isnan(bo))
    return dict(aa=aa, bb=bb, ba=ba, ab=ab, ina=ina, inb=inb, ok=ok)


def held_matrix(on, ok):
    """on: (k, n) 收盤訊號 → held: (k, n) 當天收盤持有（1=A,0=B,-1=無）。"""
    h = np.empty(on.shape, np.int8); h[:, 0] = -1; h[:, 1:] = on[:, :-1]
    for i in np.flatnonzero(~ok):
        if i > 0:
            h[:, i] = h[:, i - 1]
    return h


def sim(on, D):
    """回傳 (k, n) 每日成長倍數與換手次數（含第一次買進）。"""
    on = np.atleast_2d(on); h = held_matrix(on, D["ok"])
    p = np.empty_like(h); p[:, 0] = -1; p[:, 1:] = h[:, :-1]
    g = np.where(h == 1, np.where(p == 1, D["aa"], np.where(p == 0, D["ba"], D["ina"])),
                 np.where(h == 0, np.where(p == 0, D["bb"], np.where(p == 1, D["ab"], D["inb"])), 1.0))
    return g, (h != p)[:, 1:].sum(1), h


def fast_metrics(g, dates):
    """(k,n) 倍數 → cagr, sharpe, mdd（跟 S.metrics 同定義）。"""
    r = g[:, 1:] - 1
    eq = np.cumprod(np.c_[np.ones(len(g)), g[:, 1:]], 1)
    yrs = (pd.Timestamp(dates[-1]) - pd.Timestamp(dates[0])).days / 365.25
    mdd = (eq / np.maximum.accumulate(eq, 1) - 1).min(1)
    return {"cagr": eq[:, -1] ** (1 / yrs) - 1, "sharpe": r.mean(1) / r.std(1, ddof=1) * np.sqrt(250), "mdd": mdd}


def keep(m):
    return {k: round(float(m[k]), 5) for k in ("cagr", "mdd", "sharpe")}


def evaluate(ret, held, z_ret, L_=None, Z_=None, transform=None):
    """一個變體在三個期間的指標＋四條標準。transform(ret)->ret 用在 E2。"""
    L_, Z_ = L if L_ is None else L_, Z if Z_ is None else Z_
    out = {}
    for p, (a, b) in PER.items():
        f = transform or (lambda x: x)
        r = f(S.cut(ret, a, b)); z = f(S.cut(z_ret, a, b))
        w = float((S.cut(held, a, b).iloc[1:] == 1).mean())
        mix = f(S.cut(S.mix_curve(w, L_, Z_), a, b))
        m, bz, mm = S.metrics(r), S.metrics(z), S.metrics(mix)
        out[p] = {"rule": keep(m), "b0050": keep(bz), "mix": keep(mm), "w": round(w, 4), "fails": S.fails(m, bz, mm)}
    return out


def dump(name, obj):
    f = SCR / f"{name}.json"; f.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=float))
