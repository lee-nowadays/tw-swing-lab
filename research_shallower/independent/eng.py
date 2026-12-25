import pandas as pd, numpy as np
D='/home/claude/data/'
_p=pd.read_csv(D+'prices.csv',parse_dates=['date'])
_a=pd.read_csv(D+'corporate_actions.csv',parse_dates=['date'])
def tw():
    q=_p.pivot(index='date',columns='stock_id'); C=q['close'].copy(); O=q['open'].copy()
    for s in ['0050','00631L']:
        f=pd.Series(1.,C.index)
        for r in _a[_a.stock_id==s].itertuples(): f[f.index<r.date]*=r.after_price/r.before_price
        C[s]*=f; O[s]*=f
    return C.index, C['TAIEX'], O[['00631L','0050']].values, C[['00631L','0050']].ffill().values
def S(c,n,b,init=False):
    m=c.rolling(n).mean().values; v=c.values; st=init; out=np.full(len(v),np.nan)
    for i in range(len(v)):
        if np.isnan(m[i]): continue
        if v[i]>m[i]*(1+b): st=True
        elif v[i]<m[i]*(1-b): st=False
        out[i]=st
    return out
ONE=(0.,1.)
def fromsig(s,on,off): return [ONE if np.isnan(x) else (on if x else off) for x in s]
def P4(c,ns=100,nl=200,b=.02,off=(0.,0.),init=False):
    a,d=S(c,ns,b,init),S(c,nl,b,init)
    return [ONE if np.isnan(x+y) else ((1.,0.) if x+y==2 else ONE if x+y==1 else off) for x,y in zip(a,d)]
def P8(c,th=.15,rec=.10,red=(.5,.5)):
    s=S(c,200,.02); g=(c/c.rolling(200).mean()-1).values; h=False; o=[]
    for x,d in zip(s,g):
        if np.isnan(x): o.append(ONE); continue
        if d>th: h=True
        elif d<=rec: h=False
        o.append((red if h else (1.,0.)) if x else ONE)
    return o
def P9(c,th=.08,rec=.04,minp=1,carry=False):
    s=S(c,200,.02); dd=(1-c/c.rolling(250,min_periods=minp).max()).values; cut=False; o=[]; prev=0
    for i,x in enumerate(s):
        if np.isnan(x) or np.isnan(dd[i]): o.append(ONE); continue
        if not x: cut=False if not carry else cut; o.append(ONE)
        else:
            if not prev==1 and not carry: cut=False
            elif i and dd[i]>th and dd[i-1]<=th: cut=True
            elif dd[i]<=rec: cut=False
            o.append(ONE if cut else (1.,0.))
        prev=x
    return o
def P10(c,tgt=.20,n=60,log=False,init=None):
    r=np.log(c).diff() if log else c.pct_change()
    v=(r.rolling(n).std()*np.sqrt(250)).values; cur=init; o=[]
    for x in v:
        if np.isnan(x): o.append(ONE); continue
        raw=min(max(tgt/x,0),2); q=np.floor(raw*4+.5)/4
        if cur is None: cur=q
        elif abs(q-cur)>=.25-1e-9 and abs(raw-cur)>.2: cur=q
        o.append((0.,cur) if cur<=1 else (cur-1,2-cur))
    return o
def run(dates,O,C,W,start=0,cap=5e5,comm=.001425*.6,minfee=20.,tax=.001,slip=.001,band=.05,first='next',rebal='close',fullout=False):
    """W[t]: weights decided at close t, filled at next open. first: 'next' or 'open0'."""
    n=len(dates); sh=np.zeros(2); cash=cap; nav=np.full(n,np.nan); trades=[]; done=None; pend=None
    mon=dates.month.values; bought=False
    def fee(v): return max(v*comm,minfee) if (comm>0 and v>0) else 0.
    def dotrade(t,w):
        nonlocal sh,cash
        px=O[t]; inv=[k for k in (0,1) if sh[k]>0 or w[k]>0]
        if any(np.isnan(px[k]) for k in inv): return False
        E=cash+sum(sh[k]*px[k] for k in inv); tg=[w[k]*E for k in (0,1)]; did=False
        for k in inv:
            cv=sh[k]*px[k]
            if cv-tg[k]>1e-6*E:
                q=sh[k]-tg[k]/px[k]; g=q*px[k]*(1-slip); cash+=g-fee(g)-g*tax; sh[k]-=q
                if tg[k]==0: sh[k]=0.
                did=True
        buys={k:tg[k]-sh[k]*px[k] for k in inv if tg[k]-sh[k]*px[k]>1e-6*E}
        if buys:
            tot=sum(buys.values()); need=sum(v*(1+slip)+fee(v*(1+slip)) for v in buys.values())
            sc=min(1.,cash/need)
            for k,v in buys.items():
                v*=sc; g=v*(1+slip); f=fee(g)
                if g+f>cash: g=cash-f if minfee and f==minfee else cash/(1+comm); f=cash-g if g+f>cash else f
                sh[k]+=g/(1+slip)/px[k]; cash-=g+f; did=True
        return did
    for t in range(start,n):
        if t==start and first=='open0': pend=W[t] if False else ONE
        if rebal=='open' and pend is None and done is not None and t>start and mon[t]!=mon[t-1]:
            e=nav[t-1]; 
            if any(abs(sh[k]*C[t-1][k]/e-done[k])>band for k in (0,1)): pend=done
        if pend is not None:
            inv=[k for k in (0,1) if sh[k]>0 or pend[k]>0]
            if not any(np.isnan(O[t][k]) for k in inv):
                if dotrade(t,pend):
                    if bought: trades.append(t)
                    bought=True
                done=pend; pend=None
        nav[t]=cash+(sh*np.nan_to_num(C[t])).sum()
        w=W[t]
        if done is None or w!=done: pend=w
        else:
            if pend is not None and pend!=w: pend=None   # reverted before fill
            if rebal=='close' and t>start and mon[t]!=mon[t-1] and any(abs(sh[k]*C[t][k]/nav[t]-w[k])>band for k in (0,1) if True): pend=w
    return pd.Series(nav,dates),trades
def st(nav,trades=None,a=None,b=None):
    x=nav.dropna()
    if a:
        prior=x[x.index<a]; x=x[(x.index>=a)]
        if len(prior): x=pd.concat([prior.iloc[-1:],x])
    if b: x=x[x.index<=b]
    pk=x.cummax(); dd=x/pk-1; yrs=(x.index[-1]-x.index[0]).days/365.25
    last=x.index[0]; best=0; span=None
    pv=-1.
    for d,v in x.items():
        if v>=pv:
            if (d-last).days>best and under: best=(d-last).days; span=(last,d)
            pv=v; last=d; under=False
        else: under=True
    if under and (x.index[-1]-last).days>best: best=(x.index[-1]-last).days; span=(last,x.index[-1])
    k=None if trades is None else sum(1 for t in trades if nav.index[t]>x.index[0] and nav.index[t]<=x.index[-1])
    return dict(cagr=100*((x.iloc[-1]/x.iloc[0])**(1/yrs)-1),mdd=100*dd.min(),n=k,uw=best,span=span)
def falls(c,th=.2):
    out=[]; pk=c.iloc[0]; pd_=c.index[0]; lo=pk; ld=pd_
    for d,v in c.items():
        if v>=pk:
            if lo/pk-1<=-th: out.append((pd_,ld,lo/pk-1))
            pk=v;pd_=d;lo=v;ld=d
        elif v<lo: lo=v;ld=d
    if lo/pk-1<=-th: out.append((pd_,ld,lo/pk-1))
    return out
