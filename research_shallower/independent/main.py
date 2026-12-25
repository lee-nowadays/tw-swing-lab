import sys; sys.path.insert(0,'/home/claude/indep')
from eng import *
from eng import _p
import json
dt,X,O,C=tw(); H=(1.,0.)
F=falls(X); print('falls',[(str(a.date()),str(b.date()),round(100*x,2)) for a,b,x in F])
s200=S(X,200,.02); 
V={'R0':fromsig(s200,H,ONE),'0050':[ONE]*len(X),'00631L':[H]*len(X),
'P1':fromsig(s200,(.5,.5),ONE),'P2':fromsig(s200,(.5,.5),(0.,.5)),
'P3':fromsig(s200,H,(0.,0.)),'P4':P4(X),'P8':P8(X),'P9':P9(X),'P10':P10(X),
'P2 L40':fromsig(s200,(.4,.6),(0.,.5)),'P2 L60':fromsig(s200,(.6,.4),(0.,.5)),
'P2 off0':fromsig(s200,(.5,.5),(0.,0.)),'P2 off25':fromsig(s200,(.5,.5),(0.,.25)),'P2 off75':fromsig(s200,(.5,.5),(0.,.75))}
FF=[f for f in F if f[0].year>=2018]
def row(k,W,**kw):
    nav,tr=run(dt,O,C,W,**kw); a=st(nav,tr); b=st(nav,tr,b='2021-12-31'); c=st(nav,tr,a='2022-01-01')
    L=[100*(nav[y]/nav[x]-1) for x,y,_ in FF]
    return a,b,c,L,nav,tr
if __name__=='__main__':
    for k,W in V.items():
        a,b,c,L,nav,tr=row(k,W)
        print(f"{k:9s} {a['cagr']:6.2f} {a['mdd']:7.2f} {a['n']:4d} {a['uw']:5d} | {b['cagr']:6.2f} {b['mdd']:7.2f} {b['n']:4d} {b['uw']:5d}| {c['cagr']:6.2f} {c['mdd']:7.2f} {c['n']:4d} {c['uw']:5d}|"+' '.join(f'{x:7.2f}' for x in L)+f" avg {np.mean(L):.2f}",a['span'][0].date(),a['span'][1].date())
    # R0 state log
    for k in('R0',):
        nav,tr=run(dt,O,C,V[k]); print([str(dt[t].date()) for t in tr])
