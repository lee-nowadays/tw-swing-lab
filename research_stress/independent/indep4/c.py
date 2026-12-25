from core import *; import json
C,O,AC,AO,SC=load(); dt=C.index; N=len(dt); tx=C.TAIEX
u=pd.read_csv(D+'us_prices.csv',parse_dates=['date']); t=u[u.stock_id=='TSM'].set_index('date')
fx=pd.read_csv(D+'usdtwd.csv',parse_dates=['observation_date'],na_values='.').set_index('observation_date').DEXTAUS.ffill()
al=dt.union(t.index).union(fx.index)
def loc(col): return (t[col].reindex(al).ffill()*fx.reindex(al).ffill()).reindex(dt)
tr,pr=loc('adj_close'),loc('close')
c50=AC['0050'].ffill(); s50=SC['0050'].ffill()
yrs=(dt[-1]-dt[0]).days/365.25; cg=lambda x:(x)**(1/yrs)-1
def rest(idx,tsm,w0,freq,prem,s0):
    # endpoints of each period; prem=terminal ADR premium removed: 'even' or concentrated since s0
    per=dt.to_period(freq); ends=[0]+[i for i in range(1,N) if i==N-1 or per[i]!=per[i+1]]
    yy=np.clip((dt-pd.Timestamp(s0)).days.values/(dt[-1]-pd.Timestamp(s0)).days,0,1); T=tsm.values/(1+prem)**yy
    w=w0; adj=np.zeros(N); W=[(str(dt[0].date()),w0)]
    for x,y in zip(ends[:-1],ends[1:]):
        ri=idx.values[y]/idx.values[x]-1; rt=T[y]/T[x]-1; rr=(ri-w*rt)/(1-w)
        adj[x+1:y+1]=np.log((1+rr)/(1+ri))/(y-x)
        w=w*(1+rt)/(1+ri); W.append((str(dt[y].date()),w))
    return adj,dict(W)
a=[AO['0050'],AC['0050'],AO['00631L'],AC['00631L']]
def run(w50,wt,freq,prem,s0,keep=False):
    a50,W50=rest(c50,tr,w50,freq,prem,s0); a50p,_=rest(s50,pr,w50,freq,prem,s0); aT,WT=rest(tx,pr,wt,freq,prem,s0)
    F=lambda x:np.exp(np.cumsum(x))
    act=c50.iloc[-1]/c50.iloc[0]; cf=act*F(a50)[-1]
    ex=cg(s50.iloc[-1]/s50.iloc[0])-cg(tx.iloc[-1]/tx.iloc[0]); exc=cg(s50.iloc[-1]/s50.iloc[0]*F(a50p)[-1])-cg(tx.iloc[-1]/tx.iloc[0]*F(aT)[-1])
    o=dict(w50=w50,wT=wt,freq=freq,prem=prem,since=s0,end_w50=list(W50.values())[-1],end_wT=list(WT.values())[-1],act_cagr=cg(act),rest_cagr=cg(cf),share_cagr=1-cg(cf)/cg(act),share_log=1-np.log(cf)/np.log(act),price_excess=ex,price_excess_cf=exc,share_excess=1-exc/ex,taiex_cagr=cg(tx.iloc[-1]/tx.iloc[0]),taiex_cf=cg(tx.iloc[-1]/tx.iloc[0]*F(aT)[-1]))
    if keep:
        ks=list(W50); o['weights']={k:(W50[k],WT[k]) for k in ks if k[5:7]=='12' or k==ks[0]}
    f=F(a50); txc=tx.values*F(aT); wantc=np.r_[0,state(txc)[:-1]]; wanta=np.r_[0,state(tx.values)[:-1]]
    for nm,ff in (('L_by_0050',F(2*a50)),('L_by_TAIEX',F(2*aT))):
        b=(a[0].values*f,a[1].values*f,a[2].values*ff,a[3].values*ff)
        z=np.zeros(N,int)
        r,h,nt=sim(wantc,*b); o[nm]=dict(R0=stats(r,dt)['cagr'],R0mdd=stats(r,dt)['mdd'],trades=nt-1,R0_actual_signal=stats(sim(wanta,*b)[0],dt)['cagr'],e0050=stats(sim(z,*b)[0],dt)['cagr'],e0050mdd=stats(sim(z,*b)[0],dt)['mdd'],L=stats(sim(z+1,*b)[0],dt)['cagr'])
        o[nm]['gap']=o[nm]['R0']-o[nm]['e0050']
    return o
cases=[]
for w50 in (.18,.22,.26):
    for prem in (0,.2):
        cases.append(run(w50,.136,'M',prem,'2023-01-01',keep=(w50==.22)))
cases.append(run(.22,.136,'Q',0,'2023-01-01')); cases.append(run(.22,.136,'W',0,'2023-01-01')); cases.append(run(.22,.136,'M',.2,'2015-01-05'))
R=dict(cases=cases); json.dump(R,open('part_c.json','w'),indent=1,default=float)
for x in cases:
    print({k:(round(v,3) if isinstance(v,float) else v) for k,v in x.items() if not isinstance(v,dict)}); 
    for k in ('L_by_0050','L_by_TAIEX'): print('   ',k,{q:round(v,3) for q,v in x[k].items()})
    if 'weights' in x: print({k[:4]:tuple(round(z,2) for z in v) for k,v in x['weights'].items()})
print(pr.iloc[[0,-1]]/5)
