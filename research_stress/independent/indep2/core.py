import numpy as np, pandas as pd
D='/home/claude/data/'; BUY,SELL=0.001855,0.002855
SW=(1-SELL)/(1+BUY)
def sma(x,n=200): return pd.Series(x).rolling(n).mean().to_numpy()
def states(close,up,dn,init=0):
    """state decided at each close (1 = 'on')"""
    m=sma(close); s=np.empty(len(close),int); cur=init
    for i,(c,a) in enumerate(zip(close,m)):
        if a==a:
            if c>a*up: cur=1
            elif c<a*dn: cur=0
        s[i]=cur
    return s
def held(s,init=0): return np.r_[init,s[:-1]]     # position after day-t open
def run_switch(h,on,idr,entry=True):
    """h: asset index held after open t; on/idr: [n,2] legs. returns daily returns, n switches"""
    n=len(h); r=np.empty(n); k=0
    for t in range(n):
        p=h[t-1] if t else h[0]
        f=(1+on[t,p]) if t else (1/(1+BUY) if entry else 1.)
        if h[t]!=p: f*=SW; k+=1
        r[t]=f*(1+idr[t,h[t]])-1
    return r,k
def run_cash(h,on,idr):
    n=len(h); r=np.empty(n)
    for t in range(n):
        p=h[t-1] if t else 0
        f=1+on[t] if (p and t) else 1.
        if h[t] and not p: f/=(1+BUY)
        if p and not h[t]: f*=1-SELL
        r[t]=f*(1+idr[t] if h[t] else 1)-1
    return r
def run_mix(w,month,on,idr):
    a=np.array([1-w,w]); r=np.empty(len(on)); v=1.
    for t in range(len(on)):
        a=a*(1+on[t])
        if t and month[t]!=month[t-1]:
            tot=a.sum(); d=np.array([1-w,w])*tot-a
            tot-= d[d>0].sum()*BUY - d[d<0].sum()*SELL
            a=np.array([1-w,w])*tot
        a=a*(1+idr[t]); r[t]=a.sum()/v-1; v=a.sum()
    return r
def met(r,d0,dates):
    c=np.r_[1.,np.cumprod(1+r)]; y=(dates[-1]-d0).days/365.25
    return dict(cagr=round(100*(c[-1]**(1/y)-1),2),mdd=round(100*(c/np.maximum.accumulate(c)-1).min(),2),
                sharpe=round(float(r.mean()/r.std(ddof=1)*250**.5),3))
def slc(dates,a,b):
    """return slice; explicit crash dates use close of a as base, else prior close"""
    return np.where((dates>=a)&(dates<=b))[0]
def load_us():
    d=pd.read_csv(D+'etf.csv.gz',parse_dates=['date']); q=pd.read_csv(D+'rates.csv.gz',parse_dates=['date']).set_index('date').dtb3
    return {t:g.sort_values('date').set_index('date') for t,g in d.groupby('ticker')},q
def legs(g):
    f=(g.adj_close/g.close).to_numpy(); o=g.open.to_numpy()*f; c=g.adj_close.to_numpy()
    on=np.r_[0,o[1:]/c[:-1]-1]; idr=c/o-1
    return on,idr,np.r_[idr[0],c[1:]/c[:-1]-1]
def synth(on,idr,r,rate):
    tot=2*r-0.01/252-rate/100/252; on2=2*on
    return on2,(1+tot)/(1+on2)-1,tot
def load_tw():
    p=pd.read_csv(D+'prices.csv',parse_dates=['date'],dtype={'stock_id':str}); ca=pd.read_csv(D+'corporate_actions.csv',parse_dates=['date'],dtype={'stock_id':str})
    out={}
    for s in ['TAIEX','0050','00631L']:
        g=p[p.stock_id==s].sort_values('date').set_index('date').copy(); f=pd.Series(1.,g.index)
        for x in ca[ca.stock_id==s].itertuples(): f[f.index<x.date]*=x.after_price/x.before_price
        g['ao']=g.open*f; g['ac']=g.close*f; out[s]=g
    return out
