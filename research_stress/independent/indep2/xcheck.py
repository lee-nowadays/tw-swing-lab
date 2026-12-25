# cross-checks: bootstrap engine on the real (identity) path vs switch engine; share-level re-simulation
import contextlib,io
with contextlib.redirect_stdout(io.StringIO()):
    from tw import *
o={}
idx=np.repeat(np.arange(N)[:,None],1,1); V,A,B,md,ma,_,sh,ks=sim(idx,0.)
r,_=run_switch(h,ON,ID); hh=h.copy()
# bootstrap engine drops day0 (no return); its MA starts one close later
s=held(states(X.close.to_numpy()[1:],1.02,.98)); rr,_=run_switch(np.r_[0,s],ON,ID)
print('boot engine',V[0],md[0],'switch engine',np.prod(1+rr[201:]), 'A',A[0])
# explicit shares, cash accounting
g1,g2=w['0050'],w['00631L']; op=[g1.ao.reindex(d),g2.ao.reindex(d)]; cl=[g1.ac.reindex(d).ffill(),g2.ac.reindex(d).ffill()]
sg=X.close.rolling(200).mean(); want=0; p=0; sh=1/(op[0].iloc[0]*(1+BUY)); eq=[]
for t in range(len(d)):
    if want!=p:
        cash=sh*op[p].iloc[t]*(1-SELL); p=want; sh=cash/(op[p].iloc[t]*(1+BUY))
    eq.append(sh*cl[p].iloc[t]); c,m=X.close.iloc[t],sg.iloc[t]
    if c>1.02*m: want=1
    elif c<.98*m: want=0
eq=np.r_[1,eq]; print('share-level CAGR',eq[-1]**(365.25/(d[-1]-d[0]).days)-1,'MDD',(eq/np.maximum.accumulate(eq)-1).min(),'dd trough',d[np.argmin(eq/np.maximum.accumulate(eq))-1])
a=json.load(open('us.json')); b=json.load(open('tw.json')); a.update(b); a['assumptions']='see report.md'
json.dump(a,open('results.json','w'),indent=1,ensure_ascii=False)
