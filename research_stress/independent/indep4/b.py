from core import *; import json, itertools
from scipy.optimize import brentq
C,O,AC,AO,SC=load(); dt=C.index; N=len(dt); tx=C.TAIEX.values
a=(AO['0050'].values,AC['0050'].values,AO['00631L'].values,AC['00631L'].values)
R={}
g=lambda x:stats(sim(np.r_[0,state(tx)[:-1]],*a,drag=x)[0],dt)['cagr']-stats(sim(np.ones(N,int),*a,drag=x)[0],dt)['cagr']
R['vsL_drag_negative_root']=brentq(g,-.1,.0)
R['rebound_after_1120']=[C.TAIEX['2026-11-20':].max()/C.TAIEX['2026-11-20']-1,str(C.TAIEX['2026-11-20':].idxmax())]
ns=list(range(50,301,25)); bs=[0,.01,.02,.03,.04,.05]
E=[];lab=[]
for n in ns:
    for b in bs: E.append(sim(np.r_[0,state(tx,n,b)[:-1]],*a)[0]); lab.append((n,b))
E=np.array(E).T; full=[stats(E[:,k],dt) for k in range(E.shape[1])]
R['grid']={f'{n}/{b}':[f['cagr'],f['mdd'],f['sharpe']] for (n,b),f in zip(lab,full)}
i=lab.index((200,.02)); cg=np.array([f['cagr'] for f in full]); sh=np.array([f['sharpe'] for f in full])
R['R0_rank']=dict(cagr=int((cg>cg[i]).sum()+1),sharpe=int((sh>sh[i]).sum()+1),of=len(lab),best_cagr=lab[cg.argmax()],best_sharpe=lab[sh.argmax()],median_cagr=float(np.median(cg)),n_beat_L=int((cg>.30098).sum()))
def cscv(E,S=16):
    r=E[1:]/E[:-1]-1; T=len(r)//S*S; r=r[len(r)-T:]; r=r.reshape(S,T//S,-1)
    A=r.sum(1);B=(r**2).sum(1);Lg=np.log1p(r).sum(1); n=T/2
    X=np.array(list(itertools.combinations(range(S),S//2))); M=np.zeros((len(X),S)); M[np.arange(len(X))[:,None],X]=1; o={'T':T,'splits':len(X)}
    def SR(M): s=M@A; return (s/n)/np.sqrt((M@B-s*s/n)/(n-1))
    for nm,f in (('cagr',lambda M:M@Lg),('sharpe',SR)):
        I=f(M);Q=f(1-M); k=I.argmax(1); v=Q[np.arange(len(X)),k][:,None]
        rk=((Q<v-1e-12).sum(1)+((abs(Q-v)<=1e-12).sum(1)+1)/2)/(Q.shape[1]+1)
        q=np.bincount(k,minlength=len(lab)); top=q.argsort()[::-1][:3]
        # R0's OOS median rank for comparison
        o[nm]=dict(pbo=float((rk<=.5).mean()),median_oos_rank=float(np.median(rk)),most_selected=[(lab[t],float(q[t]/len(X))) for t in top],best_vs_R0_oos_win=float((v[:,0]>Q[:,i]).mean()))
    return o
R['pbo_full']=cscv(E); R['pbo_after300']=cscv(E[300:])
json.dump(R,open('part_b.json','w'),indent=1,default=float); print(json.dumps(R,indent=None,default=float))
