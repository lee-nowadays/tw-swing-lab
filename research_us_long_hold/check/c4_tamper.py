"""獨立檢查 4：亂改測試（原程式 lh.py）。選股日 d 當天（含）以後申報的數字、d 之後的股價、分割、股利全部亂改，挑出來的應該一樣。"""
import json, os, shutil, sys, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore"); sys.path.insert(0, "research_us_long_hold"); from lh import *
D, OUT = sys.argv[1], sys.argv[2]; X = Data(D); F0 = pd.read_csv(f"{H}/out/facts.csv.gz", keep_default_na=False, dtype=str); P0 = pd.read_parquet(f"{D}/px.parquet"); res = {}
me = pd.Series(X.cal).groupby(pd.Series(X.cal).str[:7]).max()
for m in ("2011-05", "2014-05", "2016-05", "2018-11", "2021-05", "2024-05"):
    d = me[m]; rng = np.random.default_rng(int(m[:4])); T = "/tmp/tam"; shutil.rmtree(T, ignore_errors=True); os.makedirs(f"{T}/out"); shutil.copy(f"{H}/map.csv", T); shutil.copy(f"{H}/out/companies.csv", f"{T}/out")
    F = F0.copy(); late = (F.filed >= d).to_numpy(); v = pd.to_numeric(F.val, errors="coerce").to_numpy().copy(); v[late] *= rng.choice([-1, 1], late.sum(), p=[.3, .7]) * np.exp(rng.normal(0, 1.5, late.sum())); F["val"] = v; F.to_csv(f"{T}/out/facts.csv.gz", index=False, compression={"method": "gzip", "compresslevel": 1})
    P = P0.sort_values(["sym", "date"]).copy(); aft = (P.date > d).to_numpy(); P.loc[aft, "close"] *= np.exp(rng.normal(0, .3, aft.sum())); P.loc[aft, "div"] = rng.random(aft.sum()) * (rng.random(aft.sum()) < .01) * P.close[aft]
    P["split"] = P.split.astype(float).fillna(0); sp0 = P[aft & (P.split > 0)].groupby("sym").split.prod(); k = {y: rng.choice([.1, .5, 2, 3, 7]) for y in P.sym.unique()}      # 之後的分割全部換掉：原來的拿掉、改成隨機一次；之前的收盤價照新的分割重新還原（Yahoo 的做法）
    P.loc[aft, "split"] = 0.0; adj = P.sym.map(sp0).fillna(1.0) / P.sym.map(k); bef = ~aft; P.loc[bef, "close"] *= adj[bef]; P.loc[bef, "div"] *= adj[bef]; fst = P[aft].groupby("sym").head(1).index; P.loc[fst, "split"] = P.loc[fst, "sym"].map(k)
    nofut = set(P.sym) - set(P[aft].sym); q = P.sym.isin(nofut) & bef; P.loc[q, ["close", "div"]] = P.loc[q, ["close", "div"]].mul(P.sym[q].map(k).astype(float), axis=0); P.to_parquet("/tmp/tam/px.parquet", index=False)
    Y = Data(T, base=T); a = X.ranks(X.table(d)); o = {"scrambled_facts": int(late.sum()), "sym_changed_by_future": sorted(e for e in X.members(d) if X.sym.get(e) != Y.sym.get(e))}
    raw = X.ranks(Y.table(d)); Y.sym = dict(X.sym); b = X.ranks(Y.table(d)); T1, T2 = X.table(d), Y.table(d); num = [c for c in T1.columns if c not in ("fy", "epsf", "px")]; df = (T1[num] - T2[num]).abs() > 1e-6 * T1[num].abs() + 1e-12; o["cells_changed"] = {c: list(df.index[df[c]])[:8] for c in num if df[c].any()}
    o["top40_same_matching_fixed"] = {r: a[r][:40] == b[r][:40] for r in a}; o["top20_same_matching_redone"] = {r: sorted(set(a[r][:20]) ^ set(raw[r][:20])) for r in a}; o["same_names"] = {r: len(set(a[r][:20]) & set(b[r][:20])) for r in a}; res[d] = o; print(d, o)
json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1)
