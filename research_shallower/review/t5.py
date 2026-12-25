from common import *
import json,time
t0=time.time()
V=versions(); names=[];R=[];X=[]
for k,L in V.items():
    for nm,f in L:
        W=f(T); r,_=simulate(W,A2,A1); names.append(k+nm); R.append(r.to_numpy()); X.append((2*W[:,0]+W[:,1]).mean())
rj=json.load(open(ROOT/'research_shallower/results_tw.json'))
rR=simulate(sw(T,"R0"),A2,A1)[0].to_numpy(); rB=simulate(bh(N),A2,A1)[0].to_numpy()
W0=sw(T,"R0"); x0=(2*W0[:,0]+W0[:,1]).mean()
i2=names.index("P2主"); yrs=(pd.Timestamp(T.index[-1])-pd.Timestamp(T.index[0])).days/365.25
ws=np.linspace(0,1,21)
L1=np.array([w*rR+(1-w)*rB for w in ws]); L2=np.array([w*rR for w in ws]); A=np.array(R)
def stats(M,y):
    e=np.cumprod(1+M,axis=1); pk=np.maximum.accumulate(np.maximum(e,1),axis=1); return e[:,-1]**(1/y)-1,(e/pk-1).min(1)
def edges(ix,y):
    c,m=stats(A[:,ix],y); best=np.full(len(c),-9.)
    for L in (L1,L2):
        cc,mm_=stats(L[:,ix],y); o=np.lexsort((cc,mm_)); best=np.maximum(best,np.interp(m,mm_[o],cc[o]))
    cr,mr=stats(rR[None,ix],y); return c-best,m-mr[0],c-cr[0],m,mr[0],c-stats(rB[None,ix],y)[0][0]
base=edges(np.arange(1,N),yrs); e0=base[0]; print('obs edge P2 (daily-rebal frontier)',e0[i2],'max',max(zip(e0,names)))
# mean-diff tests
rP=A[i2]
w_exp=X[i2]/x0
f=lambda w:stats((w*rR)[None,1:],yrs)[1][0]
w_mdd=min(np.linspace(.4,1,601),key=lambda w:abs(f(w)-stats(rP[None,1:],yrs)[1][0])); w_vol=rP.std()/rR.std()
print('exposure P2',X[i2],'R0',x0,'w_exp',w_exp,'w_mdd',w_mdd,'w_vol',w_vol)
rng=np.random.default_rng(1)
def boot_idx(n,Lb):
    new=rng.random(n)<1/Lb; st=rng.integers(0,n,n); j=np.empty(n,int); c=0
    for i in range(n): c=st[i] if new[i] or i==0 else (c+1)%n; j[i]=c
    return j+1
P1=A[names.index("P1主")]
comp={'R0+cash same exposure':w_exp*rR,'R0+cash same MDD':w_mdd*rR,'R0+cash same vol':w_vol*rR,'P1 (100% 0050 when off)':P1}
IDX={Lb:[boot_idx(N-1,Lb) for _ in range(2000)] for Lb in (20,60,120)}
for k,b in comp.items():
    d=(np.log1p(rP)-np.log1p(b))[1:]; mu=d.sum()/yrs; row=[]
    for Lb in IDX:
        s=np.array([d[j-1].sum()/yrs for j in IDX[Lb]]); row.append((Lb,round(np.percentile(s,2.5)*100,1),round(np.percentile(s,97.5)*100,1),'P(<=0)',round((s<=0).mean(),3)))
    x=d-d.mean(); v=x@x/len(x)
    for l in range(1,61): v+=2*(1-l/61)*(x[l:]@x[:-l])/len(x)
    print(k,'log excess/yr %.2f%%'%(mu*100),'NW t %.2f'%(d.mean()/np.sqrt(v/len(d))),row, 'CAGRs',[round(q*100,1) for q in stats(np.array([rP,b])[:,1:],yrs)[0]])
print(time.time()-t0)
main=[i for i,n in enumerate(names) if n.endswith('主')]
for Lb in (20,60,120):
    E=[edges(j,yrs) for j in IDX[Lb][:700]]
    e=np.array([q[0] for q in E]); sh=np.array([q[1][i2] for q in E]); dc=np.array([q[2][i2] for q in E]); vb=np.array([q[5][i2] for q in E]); m=np.array([q[3][i2] for q in E])
    c=e-e0; sd=c.std(0)
    pm=(c[:,main].max(1)>=e0[i2]).mean(); pa=(c.max(1)>=e0[i2]).mean(); ts=(c/sd); tm=(ts[:,main].max(1)>=e0[i2]/sd[i2]).mean(); ta=(ts.max(1)>=e0[i2]/sd[i2]).mean()
    print(Lb,'edge P2 boot median %.1f 2.5/97.5 %.1f %.1f'%tuple(np.percentile(e[:,i2],[50,2.5,97.5])*100),'P(<=0)',(e[:,i2]<=0).mean(),'P(>=1pt)',(e[:,i2]>=.01).mean(),'single p centred',(c[:,i2]>=e0[i2]).mean(),'| familywise p raw 12/69:',pm,pa,'studentised',tm,ta,'| shallower>0',(sh>0).mean(),'>=10pt',(sh>=.1).mean(),'dc>=-6',(dc>=-.06).mean(),'g1&g2&g3',((sh>=.1)&(dc>=-.06)&(vb>0)&(e[:,i2]>=.01)).mean(),'P2 mdd worse -50',(m<-.5).mean(),'med mdd',np.median(m))
print(time.time()-t0)
# off episodes: contribution of cash half
s=S(T,200,.02); held=np.r_[False,s[:-1]]; ready=~np.isnan(ma(T,200)); off=~held&np.r_[False,ready[:-1]]
lab=np.cumsum(np.r_[0,np.diff(off.astype(int))!=0]); 
print('off episodes: from,to,days,0050 ret, contrib of half cash (log)')
d=np.log1p(rP)-np.log1p(P1); tot=0
for q in np.unique(lab[off]):
    k=(lab==q)&off; print(T.index[k][0],T.index[k][-1],k.sum(),round((np.prod(1+rB[k])-1)*100,1),round(d[k].sum()*100,1))
