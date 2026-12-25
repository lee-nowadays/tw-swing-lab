from common import *
import time
t0=time.time()
rR,rP,r3,r1p,rB=[simulate(W,A2,A1)[0] for W in (sw(T,"R0"),sw(T,"P2"),sw(T,"P3"),sw(T,"P1"),bh(N))]
fr=frontier(rR,rB)
f=lambda x:f"{x*100:6.1f}"
def line(lbl,rR,rP,rB,fr,a=None,b=None):
    R,P,B=[mm(r,a,b) for r in (rR,rP,rB)]; e=P[0]-at_same_mdd(fr,P[1],a,b)
    print(f"{lbl:28s} R0 {f(R[0])}/{f(R[1])} P2 {f(P[0])}/{f(P[1])} 0050 {f(B[0])}/{f(B[1])} | shallower {f(P[1]-R[1])} dCAGR {f(P[0]-R[0])} vs0050 {f(P[0]-B[0])} edge {f(e)}",flush=True)
    return P[1]-R[1],P[0]-R[0],P[0]-B[0],e
print(simulate(sw(T,"P2"),A2,A1)[1].sum(), time.time()-t0)
print('--- ends'); 
for e in ("2019-12-31","2020-12-31","2021-12-31","2022-12-31","2023-12-31","2024-12-31","2025-06-30","2025-12-31","2026-06-30","2026-09-30","2026-10-06","2026-11-20","2026-12-16"): line("end "+e,rR,rP,rB,fr,None,e)
print('--- starts (cut)')
for y in range(2016,2026): line("start %d"%y,rR,rP,rB,fr,f"{y}-01-01",None)
print('--- subperiods'); 
for a,b in (("2015-11-01","2018-12-31"),("2019-01-01","2021-12-31"),("2022-01-01","2024-06-30"),("2022-01-01","2026-09-30"),("2024-07-01",None)): line(f"{a}..{b}",rR,rP,rB,fr,a,b)
print('--- drop a fall (delete those days)')
fl=[x for x in falls(T) if x[0]>"2016"]
def drop(r,xs):
    k=np.ones(len(r),bool)
    for a,b in xs: k&=~((r.index>a)&(r.index<=b))
    q=r[k].copy(); 
    return q
for i in range(4):
    xs=[fl[i][:2]]; g=[drop(r,xs) for r in (rR,rP,rB)]; ff={k:[(w,drop(r,xs)) for w,r in L] for k,L in fr.items()}
    line("drop "+fl[i][0][:7],*g,ff)
print('--- other data/cost')
def alt(lbl,A2=A2,cost=TW_COST,delay=0,T_=T):
    a=[simulate(W,A2,A1,cost,delay=delay)[0] for W in (sw(T_,"R0"),sw(T_,"P2"),bh(N))]; return line(lbl,*a,frontier(a[0],a[2],cost))
for d in (0,.01,.025,.04,.06): alt(f"synthetic drag {d}",synth_2x(A1,d))
for s in (.003,.005,.01): alt(f"slip {s}",cost=dict(TW_COST,slip=s))
for d in (1,2,5): alt(f"delay {d}",delay=d)
# implied real drag
c1=A1.close.pct_change().fillna(0);c2=A2.close.pct_change().fillna(0)
yr=c1.index.str[:4]; s0=synth_2x(A1,0).close.pct_change().fillna(0)
g=pd.DataFrame({'real':np.log1p(c2),'syn0':np.log1p(s0)}).groupby(yr).sum(); g['drag']=g.syn0-g.real; print(g.round(3).T.to_string()); print('avg drag',(g.syn0.sum()-g.real.sum())/11.95, time.time()-t0)
