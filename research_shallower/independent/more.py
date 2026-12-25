import sys; sys.path.insert(0,'/home/claude/indep')
from main import *
from eng import _p
print('--restarts (R0 mdd/cagr, P2, P3, 0050)')
for y in range(2015,2024):
    i=int(np.argmax(dt.year==y)); o=[]
    for k in('R0','P2','P3','0050'):
        s=st(run(dt,O,C,V[k],start=i)[0]); o.append(f"{k} {s['cagr']:.2f}/{s['mdd']:.2f}")
    print(y,' '.join(o))
print('--MA/band sensitivity: R0, P2')
for n,b in((200,.02),(150,.02),(175,.02),(225,.02),(250,.02),(200,.0),(200,.01),(200,.03)):
    s=S(X,n,b); o=[]
    for k,w in(('R0',(H,ONE)),('P2',((.5,.5),(0.,.5)))):
        nav,tr=run(dt,O,C,fromsig(s,*w)); a=st(nav,tr); o.append((k,round(a['cagr'],2),round(a['mdd'],2),a['n'],a['uw']))
    print(n,b,o)
print('--cash line with 100% 0050 in warm-up')
for x in(1,.8,.75,.7,.65,.6,.5):
    a=st(run(dt,O,C,fromsig(s200,(x,0.),(0.,x)),band=0)[0]); print(x,round(a['cagr'],2),round(a['mdd'],2))
print('--trades filled when open sits at limit/one-price day')
q=_p.pivot(index='date',columns='stock_id'); 
for k in V:
    nav,tr=run(dt,O,C,V[k]); h=[]
    for t in tr:
        for j,(s,lim) in enumerate((('00631L',.2),('0050',.1))):
            g=O[t][j]/C[t-1][j]-1
            if abs(g)>lim*.97: h.append((str(dt[t].date()),s,round(g,3),'locked all day' if q['high'][s].iloc[t]==q['low'][s].iloc[t] else ''))
    if h: print(k,h)
print('--mdd dates')
for k in V:
    nav=run(dt,O,C,V[k])[0]; d=nav/nav.cummax()-1; t=d.idxmin(); print(k,nav[:t].idxmax().date(),t.date())
print('sharpe',{k:round(float((lambda r:r.mean()/r.std()*250**.5)(run(dt,O,C,V[k])[0].pct_change().dropna())),2) for k in V})
print('state end',V['R0'][-1],V['P2'][-1])
