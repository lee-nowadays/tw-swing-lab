from core import *
import json,time
w=load_tw(); X=w['TAIEX']; d=X.index
def lg(g):
    c=g.ac.reindex(d); pc=c.ffill().shift(); o=g.ao.reindex(d); c=c.ffill()
    miss=o.isna(); o=o.where(~miss,pc); on=(o/pc-1); on.iloc[0]=0; return on.to_numpy(),(c/o-1).to_numpy(),miss.to_numpy()
o1,i1,m1=lg(w['0050']); o2,i2,m2=lg(w['00631L'])
ON=np.c_[o1,o2]; ID=np.c_[i1,i2]
h=held(states(X.close.to_numpy(),1.02,.98)); sw=np.where(np.diff(h)!=0)[0]+1
print('switch days',[(str(d[j].date()),int(h[j]),bool(m1[j] or m2[j])) for j in sw]); print('missing',d[m1|m2].date)
z=np.zeros(len(d),int); mon=d.year*12+d.month
F={}
r,k=run_switch(h,ON,ID); F['rule']=met(r,d[0],d); F['hold0050']=met(run_switch(z,ON,ID)[0],d[0],d); F['hold00631L']=met(run_switch(z+1,ON,ID)[0],d[0],d)
mx=run_mix(h.mean(),mon,ON,ID); mx[0]=(1+mx[0])/(1+BUY)-1; F['mix']=met(mx,d[0],d); F['switches']=k; F['share2x']=round(float(h.mean()),3)
F['rule_no_entry_cost']=met(run_switch(h,ON,ID,False)[0],d[0],d)
print(F)
# E
tx=np.r_[0,X.close.to_numpy()[1:]/X.close.to_numpy()[:-1]-1][1:]
o1,i1,o2,i2=[a[1:] for a in (o1,i1,o2,i2)]; N=len(tx); print('pool',N,'days/yr',N/((d[-1]-d[0]).days/365.25))
def boot(seed,n=3000,L=2700,mb=60):
    g=np.random.default_rng(seed); idx=np.empty((L,n),np.int32); idx[0]=g.integers(0,N,n)
    for t in range(1,L):
        new=g.random(n)<1/mb; idx[t]=np.where(new,g.integers(0,N,n),(idx[t-1]+1)%N)
    return idx
R1=(1+o1)*(1+i1)-1; R2=(1+o2)*(1+i2)-1; YR=2500/250
def sim(idx,c):
    """c added to daily close-to-close return, via the intraday leg"""
    tr=tx+c; id1=(1+R1+c)/(1+o1)-1; id2=(1+R2+2*c)/(1+o2)-1
    L,n=idx.shape; px=np.cumprod(1+tr[idx],0); cs=np.vstack([np.zeros(n),np.cumsum(px,0)])
    st=np.zeros(n,bool); V=np.ones(n); A=np.ones(n);B=np.ones(n); pk=np.ones(n);pa=np.ones(n);pb=np.ones(n);md=np.zeros(n);ma=np.zeros(n);mb=np.zeros(n); pos=np.zeros(n,bool); inn=0;ks=0
    for t in range(200,L):
        m=(cs[t]-cs[t-200])/200; p=px[t-1]           # closes through t-1
        st=np.where(p>1.02*m,True,np.where(p<.98*m,False,st))
        j=idx[t]; ch=st!=pos; 
        V=V*(1+np.where(pos,o2[j],o1[j])); 
        V=np.where(ch,V*SW,V); ks+=ch.mean(); pos=st.copy(); V=V*(1+np.where(pos,id2[j],id1[j])); inn+=pos.mean()
        A=A*(1+R1[j]+c); B=B*(1+R2[j]+2*c)
        pk=np.maximum(pk,V); md=np.minimum(md,V/pk-1); pa=np.maximum(pa,A); ma=np.minimum(ma,A/pa-1); pb=np.maximum(pb,B); mb=np.minimum(mb,B/pb-1)
    return V,A,B,md,ma,mb,inn/2500,ks
def solve(idx,target):
    J=idx[200:]; f=lambda c:np.median(np.log1p(R1+c)[J].sum(0))/YR
    lo,hi=-.003,.002; tgt=np.log1p(target)
    for _ in range(22):
        m=(lo+hi)/2; lo,hi=(m,hi) if f(m)<tgt else (lo,m)
    return (lo+hi)/2
E={}; idx=boot(20261225); t0=time.time()
for nm,tg in [('as-is',None),('10%',.10),('5%',.05),('0%',0.),('-5%',-.05)]:
    c=0. if tg is None else solve(idx,tg); V,A,B,md,ma,mb,sh,ks=sim(idx,c); g=lambda x:round(100*(float(np.median(x))**(1/YR)-1),2)
    E[nm]=dict(shift_daily_bp=round(c*1e4,3),p_rule_le_0050=round(float((V<=A).mean()),4),p_rule_mdd_lt_50=round(float((md<-.5).mean()),4),p_0050_mdd_lt_50=round(float((ma<-.5).mean()),4),p_00631L_mdd_lt_50=round(float((mb<-.5).mean()),4),
      med_cagr_rule=g(V),med_cagr_0050=g(A),med_cagr_00631L=g(B),med_mdd_rule=round(100*float(np.median(md)),1),med_mdd_0050=round(100*float(np.median(ma)),1),share2x=round(float(sh),3),switches=round(float(ks),1),p_rule_negative=round(float((V<1).mean()),4))
    print(nm,E[nm],round(time.time()-t0),flush=True)
E['seeds_other']={}
for s in (1,2):
    ix=boot(s); 
    for nm,tg in [('as-is',None),('5%',.05),('0%',0.)]:
        c=0. if tg is None else solve(ix,tg); V,A,B,md,*_=sim(ix,c); E['seeds_other'][f'{s}_{nm}']=[round(float((V<=A).mean()),4),round(float((md<-.5).mean()),4)]
print(E['seeds_other'])
json.dump(dict(E=E,F=F),open('tw.json','w'),indent=1)
