import sys; sys.path.insert(0,'/home/claude/indep')
from main import *
def b(k,W,**kw):
    a,p,c,L,nav,tr=row(k,W,**kw); print(f"{k:34s} {a['cagr']:6.2f} {a['mdd']:7.2f} {a['n']:3d} {a['uw']:5d} | {p['cagr']:6.2f} {p['mdd']:7.2f} | {c['cagr']:6.2f} {c['mdd']:7.2f} | avg {np.mean(L):.2f}"); return nav
print('--alternatives'); 
for k in ['R0','0050','P1','P2','P3','P4','P8','P9','P10']:
    b(k+' base',V[k])
    b(k+' buy day-1 open',V[k],first='open0')
    if k in('P1','P2','P8','P10'):
        b(k+' rebal at open 1st day',V[k],rebal='open'); b(k+' no monthly rebal',V[k],band=9)
        b(k+' monthly rebal, no band',V[k],band=0)
    b(k+' no 20 min fee',V[k],minfee=0); b(k+' one day late',[ONE]+V[k][:-1]); b(k+' slip .3',V[k],slip=.003)
sT=S(X,200,.02,True)
b('R0 S init True',fromsig(sT,H,ONE)); b('P2 S init True',fromsig(sT,(.5,.5),(0.,.5))); b('P3 S init True',fromsig(sT,H,(0.,0.))); b('P4 S init True',P4(X,init=True))
b('P9 need 250d',P9(X,minp=250)); b('P9 no restart',P9(X,carry=True))
b('P10 log',P10(X,log=True)); b('P10 init E=1',P10(X,init=1.))
def P10nh(c):
    v=(c.pct_change().rolling(60).std()*250**.5).values; return [ONE if np.isnan(x) else (lambda q:(0.,q) if q<=1 else (q-1,2-q))(np.floor(min(.2/x,2)*4+.5)/4) for x in v]
b('P10 no hysteresis',P10nh(X))
print('--lines')
xs=np.arange(0,1.0001,.05)
R=row('R0',V['R0'])[4]; Z=row('0050',V['0050'])[4]
def navmix(a,bnav,x):
    ra=a.pct_change().fillna(0).values; rb=np.zeros(len(a)) if bnav is None else bnav.pct_change().fillna(0).values
    u,v=x,1-x; o=[1.]; m=a.index.month
    for i in range(1,len(a)):
        u*=1+ra[i]; v*=1+rb[i]; s=u+v; o.append(s)
        if m[i]!=m[i-1]: u,v=x*s,(1-x)*s
    return pd.Series(o,a.index)
def lines(mode):
    def mk(x,cash):
        if mode=='nav': return navmix(R,None if cash else Z,x)
        W=fromsig(s200,(x,0.) if cash else (x,1-x),(0.,x) if cash else ONE)
        if cash: W=[(0.,x) if np.isnan(q) else w for q,w in zip(s200,W)]
        return run(dt,O,C,W,band=0 if mode=='b0' else .05)[0]
    return {n:[mk(round(x,2),cash) for x in xs] for n,cash in (('0050',False),('cash',True))}
def interp(L,m,a,bb):
    pts=sorted((st(v,a=a,b=bb)['mdd'],st(v,a=a,b=bb)['cagr']) for v in L)
    M=[p[0] for p in pts];Y=[p[1] for p in pts]
    # R0 end = deepest normally; beyond shallowest -> shallowest point
    if m<=M[0]: return Y[0],'at/below deepest'
    if m>=M[-1]: return Y[-1],'shallower than all'
    return float(np.interp(m,M,Y)),''
for mode in('b0','b5','nav'):
    L=lines(mode)
    if mode=='b0':
        for n in L:
            print(n,[(int(round(100*x)),round(st(v)['cagr'],2),round(st(v)['mdd'],2)) for x,v in zip(xs,L[n])])
    for k in V:
        nav=row(k,V[k])[4]; o=[]
        for nm,a,bb in(('full',None,None),('15-21',None,'2021-12-31'),('22-26','2022-01-01',None)):
            s=st(nav,a=a,b=bb); y={n:interp(L[n],s['mdd'],a,bb) for n in L}
            o.append(f"{nm}: {s['cagr']:.2f} vs 0050-line {y['0050'][0]:.2f}{'*' if y['0050'][1] else ''} cash-line {y['cash'][0]:.2f}{'*' if y['cash'][1] else ''} edge {s['cagr']-max(y['0050'][0],y['cash'][0]):+.2f}")
        print(mode,k,' | '.join(o))
