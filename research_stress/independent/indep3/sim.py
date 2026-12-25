import numpy as np, pandas as pd, json, math, sys
from numpy.lib.stride_tricks import sliding_window_view as swv
Z=np.load('/home/claude/scratch/indep3/cache.npz'); D=Z['dates']; T=Z['cols']; ND=len(D); NT=len(T)
raw={k:Z[k].copy() for k in ['open','high','low','close','adj_close','volume']}
SPY=Z['spy']
import os; EXCL=set(filter(None,os.environ.get('EXCL','').split(',')))
nt=~(raw['volume']>0)                     # no trade that day -> no price
k_=raw['adj_close']/raw['close']
A={k:np.where(nt|~(raw[k]>0),np.nan,raw[k]*k_) for k in ['open','high','low','close']}
C,O,H,L=A['close'],A['open'],A['high'],A['low']; V=np.where(np.isnan(raw['volume']),np.nan,raw['volume'])
CF=pd.DataFrame(C).ffill().to_numpy()
has=~np.isnan(raw['close']); lastrow=np.array([np.flatnonzero(has[:,j])[-1] for j in range(NT)])
def ma_traded(n):
    out=np.full_like(C,np.nan)
    for j in range(NT):
        ix=np.flatnonzero(~np.isnan(C[:,j]))
        if len(ix)>=n:
            cs=np.concatenate([[0],np.cumsum(C[ix,j],dtype=np.longdouble)]); out[ix[n-1:],j]=((cs[n:]-cs[:-n])/n).astype(float)
    return out
def universe(top=250,days=40):
    tv=np.where(nt|np.isnan(raw['close']),0.0,raw['close']*np.nan_to_num(raw['volume'])); tr=(tv>0).astype(float)
    d=D.astype('datetime64[D]'); lo=np.searchsorted(d,d-np.timedelta64(days,'D'))
    ex=[j for j in range(NT) if T[j] in EXCL]; tv[:,ex]=0; tr[:,ex]=0
    U=np.zeros(C.shape,bool); avgs=np.full(C.shape,np.nan)
    for i in range(ND):
        s=tv[lo[i]:i+1].sum(0); n=tr[lo[i]:i+1].sum(0); m=np.where((n>0),s/np.maximum(n,1),-1.0)
        m[~has[i]]=-1.0     # must still exist today
        o=np.argsort(-m,kind='stable')[:top]; o=o[m[o]>0]; U[i,o]=True; avgs[i]=m
    return U,avgs
def winstat(X,n,fn,minp):
    P=np.vstack([np.full((n-1,X.shape[1]),np.nan),X]); out=np.empty_like(X)
    for i in range(ND):
        w=P[i:i+n]; ok=(~np.isnan(w)).sum(0)>=minp
        out[i]=np.where(ok,fn(np.where(np.isnan(w),{'max':-np.inf,'min':np.inf,'mean':0}[fn.__name__],w)),np.nan)
    return out
def max_(w): return w.max(0)
max_.__name__='max'
def min_(w): return w.min(0)
min_.__name__='min'
def shift(X,n): return np.vstack([np.full((n,X.shape[1]),np.nan),X[:-n]])
U,AVG=universe()
M50,M200=ma_traded(50),ma_traded(200)
hi60=winstat(shift(C,1),60,max_,54); lo10=winstat(L,10,min_,10)
v50=pd.DataFrame(V).rolling(50,min_periods=40).mean().to_numpy()
with np.errstate(invalid='ignore'):
    ENTRY=U&(C>hi60)&(V>1.5*v50)&(C>M200)
    BELOW=C<M50
    ST=np.where(lo10<0.995*C,lo10,0.9*C); STOP=np.maximum(ST,0.9*C)
    RS=np.nan_to_num(C/shift(C,126)-1,nan=-9.)
SLIP=0.001; N=5; CAP=500000.
def run(start,end,entry=ENTRY,frozen=None,slip=SLIP,gapmax=.04,cap0=CAP):
    """frozen: {(signal_row,j): exit_row}: that trade becomes idle cash occupying the slot until its original exit"""
    a=np.searchsorted(D,start); b=np.searchsorted(D,end,side='right'); frozen=frozen or {}
    cash=cap0; pos={}; sells=[]; buys=[]; eq=np.empty(b-a); tr=[]; skip={'gap':0,'stop':0,'noopen':0,'nocash':0}; inv=np.empty(b-a); nord=0
    def close(j,i,px,why):
        nonlocal cash
        p=pos.pop(j); cash+=p['n']*px
        tr.append(dict(j=j,sig=p['sig'],ein=p['ein'],out=i,n=p['n'],cost=p['cost'],pnl=p['n']*px-p['cost'],ret=p['n']*px/p['cost']-1,w=p['cost']/p['eq0'],contrib=(p['n']*px-p['cost'])/p['eq0'],why=why,frozen=p['frz']))
    for i in range(a,b):
        for j in list(pos):       # data ended for good: exit at last close
            if pos[j]['frz']: 
                if i>=pos[j]['xi']: close(j,i,1.0,'frozen')
            elif i>lastrow[j]: close(j,i,CF[i-1,j],'ended'); sells=[s for s in sells if s[0]!=j]
        keep=[]
        for j,why in sells:
            if j not in pos: continue
            if np.isnan(O[i,j]): keep.append((j,why)); continue
            close(j,i,O[i,j]*(1-slip),why)
        for j,val,stop,sig,eq0 in buys:
            if (sig,j) in frozen:
                v=min(val,cash); cash-=v
                pos[j]=dict(n=v,cost=v,sig=sig,ein=i,eq0=eq0,stop=-1,frz=True,xi=frozen[(sig,j)]); continue
            o=O[i,j]
            if np.isnan(o): skip['noopen']+=1; continue
            if o/CF[i-1,j]-1>gapmax+1e-12: skip['gap']+=1; continue
            if o<=stop: skip['stop']+=1; continue
            px=o*(1+slip); n=int(min(val,cash)/px)
            if n<=0: skip['nocash']+=1; continue
            cash-=n*px; pos[j]=dict(n=n,cost=n*px,sig=sig,ein=i,eq0=eq0,stop=stop,frz=False)
        sells=keep; buys=[]
        pend={s[0] for s in sells}; e=cash
        for j,p in pos.items():
            if p['frz']: e+=p['n']; continue
            e+=p['n']*CF[i,j]
            if j in pend: continue
            if C[i,j]<p['stop']: sells.append((j,'stop')); pend.add(j)
            elif BELOW[i,j]: sells.append((j,'ma50')); pend.add(j)
        eq[i-a]=e; inv[i-a]=1-cash/e
        # frozen slot leaves on its original exit day: treat as "selling" the evening before
        leaving=sum(1 for p in pos.values() if p['frz'] and p['xi']==i+1)
        slots=N-(len(pos)-len(pend)-leaving)
        if slots>0:
            c=np.flatnonzero(entry[i]); c=c[np.argsort(-RS[i,c],kind='stable')]
            for j in c:
                if j in pos: continue
                buys.append((j,e/N,STOP[i,j],i,e)); slots-=1; nord+=1
                if slots==0: break
    op=[dict(j=j,sig=p['sig'],ein=p['ein'],out=b,n=p['n'],cost=p['cost'],pnl=p['n']*CF[b-1,j]-p['cost'],ret=p['n']*CF[b-1,j]/p['cost']-1,contrib=(p['n']*CF[b-1,j]-p['cost'])/p['eq0'],w=p['cost']/p['eq0'],why='open',frozen=False) for j,p in pos.items() if not p['frz']]
    return dict(eq=eq,dates=D[a:b],trades=tr,open=op,skip=skip,inv=inv.mean(),orders=nord)
def stats(eq,dates):
    y=(np.datetime64(dates[-1])-np.datetime64(dates[0])).astype(int)/365.25; r=eq[1:]/eq[:-1]-1
    return dict(cagr=(eq[-1]/eq[0])**(1/y)-1,mdd=(eq/np.maximum.accumulate(eq)-1).min(),sharpe=r.mean()/r.std(ddof=1)*250**.5,final=eq[-1]/eq[0])
def spy(s,e):
    m=(D>=s)&(D<=e); return stats(SPY[m],D[m])
def ew(s,e,cost=0.0):
    a=np.searchsorted(D,s); b=np.searchsorted(D,e,side='right'); eq=[1.0]; w=None; to=0
    for i in range(a,b):
        if i>a:
            r=np.where(np.isnan(CF[i])|np.isnan(CF[i-1]),0,CF[i]/CF[i-1]-1); g=w*(1+r); g_=g.sum(); eq.append(eq[-1]*g_); w=g/g_
        t=U[i]/U[i].sum()
        if w is not None and cost:
            x=np.abs(t-w).sum(); to+=x; eq[-1]*=1-cost*x
        w=t
    return stats(np.array(eq),D[a:b])|{'turnover_yr':to/((b-a)/252)}
