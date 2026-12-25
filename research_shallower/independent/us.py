import sys; sys.path.insert(0,'/home/claude/indep')
from eng import *
e=pd.read_csv(D+'etf.csv.gz',parse_dates=['date']); rt=pd.read_csv(D+'rates.csv.gz',parse_dates=['date']).set_index('date').dtb3
H=(1.,0.)
def us(t,div=252,fee=.01,sig='close'):
    g=e[e.ticker==t].sort_values('date').set_index('date'); c=g.adj_close; o=g.open*g.adj_close/g.close
    gap=(g.index.to_series().diff().dt.days.fillna(0)).values
    f=rt.reindex(rt.index.union(g.index)).ffill().reindex(g.index).shift().bfill()/100+fee
    r=c.pct_change().fillna(0); on=(o/c.shift()-1).fillna(0)
    drag=f*gap/365 if div=='cal' else f/div
    r2=2*r-drag; r2.iloc[0]=0
    c2=(1+r2).cumprod(); o2=c2.shift().fillna(1)*(1+2*on)
    return g.index,g[sig],np.c_[o2,o],np.c_[c2,c]
kw=dict(comm=0.,minfee=0.,tax=0.,slip=.001)
for alt in({},{'div':'cal'},{'sig':'adj_close'}):
    print(alt)
    for t in['QQQ','SPY','IWM','SMH','DIA']:
        d,X,O,C=us(t,**alt); s=S(X,200,.02); o=[]
        for k,W in(('R0',fromsig(s,H,ONE)),('P2',fromsig(s,(.5,.5),(0.,.5))),('P3',fromsig(s,H,(0.,0.))),('1x',[ONE]*len(X)),('2x',[H]*len(X))):
            if alt and k in('1x','2x'): continue
            nav,tr=run(d,O,C,W,**kw); a=st(nav,tr); o.append(f"{k} {a['cagr']:.2f}/{a['mdd']:.2f} n{a['n']} uw{a['uw']}")
        print(t,d[0].date(),' | '.join(o))
