from sim import *
import time
t=time.time(); r=run('2000-01-03','2026-12-16'); print(time.time()-t); print(stats(r['eq'],r['dates']),len(r['trades']),len(r['open']),r['skip'],r['inv'],r['orders'])
print(spy('2000-01-03','2026-12-16'),ew('2000-01-03','2026-12-16'),ew('2000-01-03','2026-12-16',.001))
x=pd.DataFrame(r['trades']+r['open']); x['t']=T[x.j]; x['e']=D[x.ein]; x['o']=D[np.minimum(x.out,ND-1)]
print(x.why.value_counts(),x.w.describe()); print(x.sort_values('contrib')[['t','e','o','ret','contrib','pnl','why']].iloc[np.r_[:8,-22:0]].to_string())
print('entries/day',ENTRY[506:].sum(1).mean(),'U',U.sum(1).min())
R=np.abs(CF[1:]/CF[:-1]-1); q=np.argwhere((R>.5)&U[1:]); print([(D[i+1],str(T[j]),round(CF[i+1,j]/CF[i,j]-1,2)) for i,j in q])
junk=['COMS','CPWR','MI','STI','POM','UPC','GP','EP','SBNY','PARA','EHC','COMS']; print({k:int(U[:,list(T).index(k)].sum()) for k in junk if k in T})
j=list(T).index('AAPL'); i=list(D).index('2000-03-01'); print('AAPL',raw['close'][i,j],raw['volume'][i,j],AVG[i,j]/1e6, 'cutoff',np.sort(AVG[i])[-250]/1e6)
# brute-force check of entry on random cells
rng=np.random.default_rng(1); bad=0
W={k:pd.Series for k in ()}
for _ in range(3000):
    i=rng.integers(600,ND); j=rng.integers(NT)
    if rng.random()<.5:
        c=np.flatnonzero(ENTRY[i]); 
        if len(c)==0: continue
        j=rng.choice(c)
    s=C[:i+1,j]; f=s[~np.isnan(s)]
    if len(f)<260 or np.isnan(s[-1]) or np.isnan(s[-61:]).any(): continue
    e=bool(U[i,j] and s[-1]>s[-61:-1].max() and V[i,j]>1.5*V[i-49:i+1,j].mean() and s[-1]>f[-200:].mean()); bad+=e!=ENTRY[i,j]
print('brute mismatch',bad)
