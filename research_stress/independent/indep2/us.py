from core import *
import json
u,q=load_us(); T=pd.Timestamp; res={'A':{},'B':{},'C':{},'D':{}}
def prep(t):
    g=u[t]; on,i,r=legs(g); rate=q.reindex(g.index.union(q.index)).ffill().reindex(g.index).to_numpy()
    on2,i2,r2=synth(on,i,r,rate); return g,on,i,r,on2,i2,r2
for t,real in [('SPY','SSO'),('QQQ','QLD')]:
    g,on,i,r,on2,i2,r2=prep(t); R=u[real]; ro,ri,rr=legs(R)
    s=pd.Series(r2,g.index).reindex(R.index[1:]); x=pd.Series(rr[1:],R.index[1:]); so=pd.Series(on2,g.index).reindex(R.index[1:])
    assert s.notna().all()
    a=met(s.to_numpy(),R.index[0],s.index); b=met(x.to_numpy(),R.index[0],x.index)
    res['A'][t]=dict(real=real,start=str(R.index[0].date()),end=str(R.index[-1].date()),synth=a,actual=b,diff_cagr_pp=round(a['cagr']-b['cagr'],2),
        daily_corr=round(float(s.corr(x)),4),overnight_corr=round(float(so.corr(pd.Series(ro[1:],x.index))),4))
P=[('full',None,None),('2000-03-24..2002-10-09','c',('2000-03-24','2002-10-09')),('2007-10-09..2009-03-09','c',('2007-10-09','2009-03-09')),
   ('2010-2019','y',('2010-01-01','2019-12-31')),('2020-2026','y',('2020-01-01','2026-12-31'))]
def cut(dates,kind,ab):
    """(first return index, base date)"""
    if kind is None: return 0,len(dates),dates[0]
    a,b=T(ab[0]),T(ab[1])
    i0=np.searchsorted(dates,a)+(1 if kind=='c' else 0)
    if kind=='c' and dates[0]>a: i0=1 if False else 0
    i1=np.searchsorted(dates,b,side='right'); return i0,i1,(dates[i0-1] if i0 else dates[0])
for t in ['SPY','QQQ','IWM','DIA','SMH','^NDX','^GSPC','^IXIC']:
    g,on,i,r,on2,i2,r2=prep(t); d=g.index; mon=d.year*12+d.month
    ON=np.c_[on,on2]; ID=np.c_[i,i2]; h=held(states(g.close.to_numpy(),1.02,.98))
    rule,k=run_switch(h,ON,ID); z=np.zeros(len(d),int); h1,_=run_switch(z,ON,ID); h2,_=run_switch(z+1,ON,ID)
    o={}
    for n,kind,ab in P:
        a,b,base=cut(d,kind,ab); w=h[a:b].mean(); mx=run_mix(w,mon[a:b],ON[a:b],ID[a:b])
        if a==0: mx[0]=(1+mx[0])/(1+BUY)-1
        else:    # first overnight leg belongs to window
            pass
        o[n]=dict(start=str(base.date()),partial=bool(kind and base>T(ab[0])),share2x=round(float(w),3),rule=met(rule[a:b],base,d[a:b]),x1=met(h1[a:b],base,d[a:b]),x2=met(h2[a:b],base,d[a:b]),mix=met(mx,base,d[a:b]))
    o['switches']=k; res['B'][t]=o
    # C
    c=lambda r:np.r_[1.,np.cumprod(1+r)]
    first=[j for j in range(len(d)) if j==0 or (d[j].quarter!=d[j-1].quarter)]
    L=[]
    for warm in (0,1):
        rows=[]
        for j in first:
            e=d[j]+pd.DateOffset(years=10)
            if e>d[-1]: break
            if warm and j<200: continue
            m=np.searchsorted(d,e,side='right')
            A=met(rule[j+1:m],d[j],d[j+1:m]);B=met(h1[j+1:m],d[j],d[j+1:m]); 
            ra=np.prod(1+rule[j+1:m]); rb=np.prod(1+h1[j+1:m]); rows.append((str(d[j].date()),A['cagr'],B['cagr'],A['mdd'],ra<=rb))
        L.append(rows)
    f=lambda x:dict(n=len(x),lose=round(np.mean([y[4] for y in x]),4),n_lose=int(sum(y[4] for y in x)),mdd50=round(np.mean([y[3]<-50 for y in x]),4),n_mdd50=sum(y[3]<-50 for y in x),median_excess=round(float(np.median([y[1]-y[2] for y in x])),2),worst=min(((round(y[1]-y[2],2),y[0]) for y in x)))
    res['C'][t]=dict(all=f(L[0]),warm_only=f(L[1]))
rw=res['C']; res['C']['pooled']={k:dict(n=sum(rw[t][k]['n'] for t in rw if t!='pooled'),lose=round(sum(rw[t][k]['n_lose'] for t in rw if t!='pooled')/sum(rw[t][k]['n'] for t in rw if t!='pooled'),4),mdd50=round(sum(rw[t][k]['n_mdd50'] for t in rw if t!='pooled')/sum(rw[t][k]['n'] for t in rw if t!='pooled'),4)) for k in ['all','warm_only']}
g,on,i,r,*_=prep('QQQ'); d=g.index
bh=run_cash(np.ones(len(d),int),on,i)
PD=[('full',None,None),('since_MA','m',None),('2000-2009','y',('2000-01-01','2009-12-31')),('2010-2019','y',('2010-01-01','2019-12-31')),('2020-2026','y',('2020-01-01','2026-12-31'))]
for n,s in [('hold',None)]+[(f'band{b}',b) for b in (0,1,2,3)]:
    if s is None: x=bh;h=np.ones(len(d),int)
    elif s==0:
        m=sma(g.close.to_numpy()); h=held((g.close.to_numpy()>m).astype(int)); x=run_cash(h,on,i)
    else: h=held(states(g.close.to_numpy(),1+s/100,1-s/100)); x=run_cash(h,on,i)
    o={}
    for nm,kind,ab in PD:
        a,b,base=(199+1,len(d),d[199]) if kind=='m' else cut(d,kind,ab)
        o[nm]={**met(x[a:b],base,d[a:b]),'invested':round(float(h[a:b].mean()),3)}
    o['trades']=int((np.diff(h)!=0).sum()); res['D'][n]=o
json.dump(res,open('us.json','w'),indent=1,default=lambda x:x.item() if hasattr(x,'item') else str(x))
for t in res['A']: print(t,res['A'][t])
for t in res['B']:
    print('\n',t,'switches',res['B'][t]['switches'])
    for n,_,_ in P:
        o=res['B'][t][n]; print(f"  {n:24s}{o['start']} {o['share2x']:.2f}"+(' PART' if o['partial'] else ''),*[f"{k}:{'/'.join(str(v) for v in o[k].values())}" for k in ['rule','x1','x2','mix']])
for t in res['C']: print(t,res['C'][t])
for t in res['D']: print(t,*[f"{k}:{list(v.values())}" if isinstance(v,dict) else v for k,v in res['D'][t].items()])
