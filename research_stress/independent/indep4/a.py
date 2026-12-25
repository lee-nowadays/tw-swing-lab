from core import *; import json
from scipy.optimize import brentq
C,O,AC,AO,SC=load(); dt=C.index; N=len(dt); tx=C.TAIEX.values
a=(AO['0050'].values,AC['0050'].values,AO['00631L'].values,AC['00631L'].values)
s=state(tx); want=np.r_[0,s[:-1]]; z=np.zeros(N,int); one=z+1; R={}
R0,hold,nt=sim(want,*a); H5,_,_=sim(z,*a); HL,_,_=sim(one,*a)
R['base']={k:stats(v,dt) for k,v in dict(R0=R0,e0050=H5,L=HL).items()}; R['base']['trades']=nt-1; R['base']['fracL']=float((hold==1).sum()/(N-1))
sw=[(str(dt[i].date()),int(hold[i])) for i in range(2,N) if hold[i]!=hold[i-1]]; R['base']['switches']=sw
c=lambda w,**k: stats(sim(w,*a,**k)[0],dt)['cagr']
# 1 zigzag 20% both directions
def zz(x,down=.2,up=.2):
    out=[];mode=1;hi=lo=0
    for i in range(len(x)):
        if mode==1:
            if x[i]>=x[hi]: hi=i
            if x[i]<=x[hi]*(1-down): mode=-1; lo=i
        else:
            if x[i]<x[lo]: lo=i
            if x[i]>=x[lo]*(1+up): out.append((hi,lo,True)); mode=1; hi=i
    if mode==-1: out.append((hi,lo,False))
    return out
def newhigh(x):
    out=[];hi=0;lo=0
    for i in range(len(x)):
        if x[i]>=x[hi]:
            if x[lo]<=x[hi]*.8: out.append((hi,lo,True))
            hi=lo=i
        elif x[i]<x[lo]: lo=i
    if x[lo]<=x[hi]*.8: out.append((hi,lo,False))
    return out
for nm,f in (('zz20',zz),('until_newhigh',newhigh)):
    R['q1_'+nm]=[dict(peak=str(dt[h].date()),trough=str(dt[l].date()),confirmed=k,taiex=tx[l]/tx[h]-1,R0=R0[l]/R0[h]-1,e0050=H5[l]/H5[h]-1,L=HL[l]/HL[h]-1,held_at_peak=int(hold[h]),switches=[q for q in sw if str(dt[h].date())<q[0]<=str(dt[l].date())]) for h,l,k in f(tx)]
# 2
def be(g,lo,hi):
    xs=np.linspace(lo,hi,400); v=[g(x) for x in xs]
    r=[brentq(g,xs[i],xs[i+1]) for i in range(399) if v[i]*v[i+1]<0]; return dict(roots=r,at0=v[0],atmax=v[-1])
q={}
for nm,w in (('vs0050',z),('vsL',one)):
    q[nm]=dict(slip_total=be(lambda x:c(want,buy=.000855+x,sell=.001855+x)-c(w,buy=.000855+x,sell=.001855+x),0,.10),
     drag=be(lambda x:c(want,drag=x)-c(w,drag=x),0,.6), prem=be(lambda x:c(want,prem=x)-c(w,prem=x),0,.15))
q['vsL']['prem_not_on_hold']=be(lambda x:c(want,prem=x)-c(one),0,.15)
R['q2']=q
# 3
def yr(under,ex):
    c=AC['00631L']; ok=c.notna()&under.notna()
    rL=c.pct_change(fill_method=None); ru=under.pct_change(fill_method=None)
    m=rL.notna()&ru.notna(); out={}
    out2={}
    # multi-day variant: common dates
    cc=c[ok];uu=under[ok];r1=cc.pct_change().dropna();r2=uu.pct_change().dropna()
    for y in range(2015,2027):
        k=m&(dt.year==y); A=(1+rL[k]).prod()-1;B=(1+2*ru[k]).prod()-1
        k2=r1.index.year==y; A2=(1+r1[k2]).prod()-1;B2=(1+2*r2[k2]).prod()-1
        out[y]=dict(actual=A,synth=B,diff=A-B,ratio=(1+A)/(1+B)-1,diff_spanning=A2-B2,n=int(k.sum()))
    g=lambda y0,y1,f:float(np.mean([out[y][f] for y in range(y0,y1+1)]))
    for f in ('diff','ratio','diff_spanning'): out['avg_'+f]=dict(a15_22=g(2015,2022,f),a23_26=g(2023,2026,f))
    return out
R['q3']=dict(tr0050=yr(AC['0050'],0),taiex=yr(C['TAIEX'],0))
# 5
R['q5']={}
for e in ('2026-11-17','2026-09-30','2025-12-31','2026-12-16'):
    m=dt<=e; R['q5'][e]={k:stats(v[m],dt[m]) for k,v in dict(R0=R0,L=HL,e0050=H5).items()}
# excess date sweep
g=pd.Series(R0/HL,index=dt); m=g.iloc[1:]
R['q5_last_day_R0_behind_L']=str(m[m<1].index[-1].date()) if (m<1).any() else None
R['q5_last_day_L_behind_R0']=str(m[m>=1].index[-1].date()) if (m>=1).any() else None
R['q5_frac_R0_ahead']={str(y):float((m[m.index.year==y]>=1).mean()) for y in range(2015,2027)}
# 6
i0=int(np.searchsorted(dt,pd.Timestamp('2016-03-30'))); R['q6']={'i0':i0,'date':str(dt[i0].date())}
for conv,st in (('buy_open_0330',i0),('buy_open_next_day',i0+1)):
  for e in ('2026-12-16','2021-12-30'):
    m=int(np.searchsorted(dt,pd.Timestamp(e),side='right')); aa=[v[:m] for v in a]
    eq,h,_=sim(want[:m],*aa,start=st); w=float((h==1).sum()/(m-st)); mx=mix(w,dt[:m],*aa,start=st)
    R['q6'][conv+'_'+e]=dict(w=w,first=int(h[st]),R0=stats(eq,dt[:m]),mix=stats(mx,dt[:m]),e0050=stats(sim(z[:m],*aa,start=st)[0],dt[:m]),L=stats(sim(one[:m],*aa,start=st)[0],dt[:m]))
w=R['base']['fracL'];R['mix_full_2015']=dict(w=w,**stats(mix(w,dt,*a),dt))
json.dump(R,open('part_a.json','w'),indent=1,default=float)
np.savez('eq.npz',R0=R0,H5=H5,HL=HL)
def show(x,p=''):
    if isinstance(x,dict):
        for k,v in x.items(): show(v,p+'/'+str(k))
    elif isinstance(x,list) and x and isinstance(x[0],dict):
        for k,v in enumerate(x): show(v,p+'/'+str(k))
    else: print(p,round(x,5) if isinstance(x,float) else x)
show(R)
