from common import *
import json
# reproduce
tw=json.load(open(ROOT/'research_shallower/results_tw.json'));us=json.load(open(ROOT/'research_shallower/results_us.json'))
V=versions(); mxd=0
print(sum(len(v) for v in V.values())+3)
for k,L in V.items():
    for j,(nm,f) in enumerate(L):
        m=metrics(simulate(f(T),A2,A1)[0]); o=tw['versions'][k][j]['full']; mxd=max(mxd,abs(m['cagr']-o['cagr']),abs(m['mdd']-o['mdd']))
print('repro maxdiff',mxd)
# truncation TW & US QQQ
def trunc(T,cuts,lbl):
    bad={}
    for k,L in V.items():
        for nm,f in L:
            F=f(T)
            for c in cuts:
                G=f(T.iloc[:c]); d=np.flatnonzero(np.abs(G-F[:c]).max(1)>1e-9)
                if len(d): bad.setdefault((k,nm),[]).append((T.index[c-1],len(d),[T.index[x] for x in d[-3:]]))
    print(lbl,'mismatches',bad)
rng=np.random.default_rng(0)
trunc(T,sorted(rng.integers(150,N,40)),'TW')
Q,_,_=us_data('QQQ'); trunc(Q,sorted(rng.integers(150,len(Q),10)),'QQQ')
# QQQ sleeve of P13
s=S(Q,200,.01); print('P13 sig',all((S(Q.iloc[:c],200,.01)==s[:c]).all() for c in rng.integers(150,len(Q),40)))
# weeks
d=pd.to_datetime(T.index); wk=d.to_period('W-SUN'); last=np.r_[wk[1:]!=wk[:-1],False]
x=pd.Series(d.dayofweek[last]).value_counts(); print('last weekday-of-week counts',x.to_dict()); print([str(q.date()) for q in d[last&(d.dayofweek<3)]])
# month drift trades, trade list for P2
for k in('R0','P2'):
    r,t=simulate(sw(T,k),A2,A1); print(k,t.sum(),[T.index[i] for i in np.flatnonzero(t)])
s=S(T,200,.02); ch=np.flatnonzero(np.diff(s.astype(int)))+1; print('switches',[(T.index[i],bool(s[i])) for i in ch]); print('on share',s.mean())
