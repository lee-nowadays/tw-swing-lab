from common import *
import rlib
f=lambda x:round(x*100,2)
rs={k:simulate(sw(T,k),A2,A1)[0] for k in("R0","P1","P2","P3")}; rB=simulate(bh(N),A2,A1)[0]
for k,r in rs.items():
    e=(1+r).cumprod(); dd=e/e.cummax()-1; print(k,{d:f(dd[d]) for d in ("2022-10-25","2025-04-09","2026-11-06","2026-11-09","2026-11-17","2026-11-18","2026-11-19","2026-11-20")},'mdd before 2026-10',f(dd[:"2026-10-05"].min()), metrics(r)['mdd_date'])
fr=frontier(rs["R0"],rB)
print('edge if P2 mdd were P1 mdd', f(metrics(rs['P2'])['cagr']-at_same_mdd(fr,metrics(rs['P1'])['mdd'])))
W=sw(T,"P2"); rd=T.rolling(200).mean().notna().to_numpy()
print('identity P2 = .5*P3+.5*0050:',np.allclose(W[rd],(.5*sw(T,"P3")+.5*bh(N))[rd]),' exposure R0-P2 const', set(np.round((2*sw(T,"R0")+sw(T,"R0")*0)[rd][:,0]+sw(T,"R0")[rd][:,1]-2*W[rd][:,0]-W[rd][:,1],6)))
for reb in ('none','monthly'):
    a,b=(1+rs['P3']).cumprod(),(1+rB).cumprod(); r=((a+b)/2).pct_change().fillna(0) if reb=='none' else mix(rs['P3'],rB,.5)
    print('half P3+half 0050',reb,[f(x) for x in mm(r)])
# 40d ma archived P1
print('archived P1 (40d, cash) monthly',[f(x) for x in mm(simulate(.5*np.column_stack([S(T,40,0),z])+.5*bh(N),A2,A1)[0])])
for d in (0,.02,.05,.10,.99):
    rlib.DRIFT=d; r,t=simulate(W,A2,A1); m=metrics(r); print('drift',d,f(m['cagr']),f(m['mdd']),t.sum(),m['underwater_days'],'gap',f(m['cagr']-.30398),f(m['cagr']-at_same_mdd(fr,m['mdd'])))
rlib.DRIFT=.05
# waiting usage
O=np.column_stack([A2.open,A1.open]); h=np.isnan(O).any(1); print('halts',list(T.index[h])); aff=[]
for k,L in versions().items():
    for nm,g in L:
        G=g(T); ch=[T.index[i] for i in range(1,N) if h[i] and (G[i-1]!=(G[i-2])).any()]
        if ch: aff.append((k,nm,ch))
print('versions with target change into halts',aff)
# 2003-14 like: P2 US by regime: edge excluding 2000-02? cost: gate2/gate1 if registered on data to 2026-10-05
# all six gates TW parts by month-end end date
rows=[]
for e in [d for d in T.index if d>="2019-01-01"][::21]+[T.index[-1]]:
    A,C,B=[metrics(cut(r,None,e)) for r in (rs['R0'],rs['P2'],rB)]; rows.append((e,C['mdd']-A['mdd']>=.1,C['cagr']-A['cagr']>=-.06,C['cagr']-at_same_mdd(fr,C['mdd'],None,e)>=.01,C['underwater_days']<=A['underwater_days']))
d=pd.DataFrame(rows,columns='end shal10 lose6 edge1 uw'.split()); d['all']=d.iloc[:,1:].all(axis=1); print(len(d),d.iloc[:,1:].mean().round(2).to_dict()); print(d[d['all']].end.tolist())
