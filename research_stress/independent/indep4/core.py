import numpy as np, pandas as pd
D='/home/claude/data/'
BUY,SELL=.001855,.002855
def load():
    p=pd.read_csv(D+'prices.csv',parse_dates=['date'])
    C=p.pivot(index='date',columns='stock_id',values='close');O=p.pivot(index='date',columns='stock_id',values='open')
    a=pd.read_csv(D+'corporate_actions.csv',parse_dates=['date'])
    AC,AO=C.copy(),O.copy(); SC=C.copy()
    for _,r in a.iterrows():
        m=C.index<r.date; f=r.after_price/r.before_price
        AC.loc[m,r.stock_id]*=f; AO.loc[m,r.stock_id]*=f
        if r.kind=='split': SC.loc[m,r.stock_id]*=f
    return C,O,AC,AO,SC
def state(tx,n=200,b=.02):
    ma=pd.Series(tx).rolling(n).mean().values; s=np.zeros(len(tx),int); cur=0
    for i in range(len(tx)):
        if not np.isnan(ma[i]):
            if tx[i]>ma[i]*(1+b): cur=1
            elif tx[i]<ma[i]*(1-b): cur=0
        s[i]=cur
    return s
def sim(want,o50,c50,oL,cL,start=1,buy=BUY,sell=SELL,drag=0.,prem=0.,days=None):
    """want[i]=position to hold from open of day i (0=0050,1=00631L). start=first purchase day.
    raw prices with NaN when halted. returns daily equity from day start-1 (=1), holdings at close."""
    n=len(c50); O=[o50,oL]; C=[c50,cL]; eq=np.full(n,np.nan); eq[start-1]=1.; pos=None; sh=0; hold=np.full(n,-1); last=[None,None]; nt=0; df=1.
    d=(1-drag)**(1/250.)
    last=[c50[start-1],cL[start-1]]
    for i in range(start,n):
        tgt=want[i]
        # drag accrues to 00631L held overnight into i
        if pos==1: sh*=d
        if pos is None:
            x=O[tgt][i]*(1+prem*(tgt==1)); sh=(1-buy)/x; pos=tgt; nt+=1   # 1 unit incl. fee, spend/(1+fee) variant negligible
        elif tgt!=pos and not np.isnan(O[0][i]) and not np.isnan(O[1][i]):
            cash=sh*O[pos][i]*(1-prem*(pos==1))*(1-sell); sh=cash*(1-buy)/(O[tgt][i]*(1+prem*(tgt==1))); pos=tgt; nt+=1
        for k in (0,1):
            if not np.isnan(C[k][i]): last[k]=C[k][i]
        eq[i]=sh*last[pos]; hold[i]=pos
    return eq,hold,nt
def mix(w,dates,o50,c50,oL,cL,start=1,buy=BUY,sell=SELL):
    n=len(c50); eq=np.full(n,np.nan); eq[start-1]=1; O=[o50,oL];C=[c50,cL]; W=np.array([1-w,w]); sh=np.zeros(2); last=np.array([c50[start-1],cL[start-1]]); pend=False
    for i in range(start,n):
        ok=not(np.isnan(o50[i]) or np.isnan(oL[i])); op=np.array([o50[i],oL[i]])
        if i==start: sh=W*(1-buy)/op
        else:
            if dates[i].month!=dates[i-1].month: pend=True
            if pend and ok:
                v=sh*op; tot=v.sum(); T=tot
                for _ in range(20):
                    dlt=W*T-v; T=tot-buy*dlt.clip(0).sum()-sell*(-dlt).clip(0).sum()
                sh=W*T/op; pend=False
        for k in (0,1):
            if not np.isnan(C[k][i]): last[k]=C[k][i]
        eq[i]=(sh*last).sum()
    return eq
def stats(eq,dates):
    ok=~np.isnan(eq); e=eq[ok]; d=dates[ok]; y=(d[-1]-d[0]).days/365.25; r=e[1:]/e[:-1]-1
    return dict(cagr=(e[-1]/e[0])**(1/y)-1,mdd=(e/np.maximum.accumulate(e)-1).min(),sharpe=r.mean()/r.std(ddof=1)*250**.5,mult=e[-1]/e[0])
