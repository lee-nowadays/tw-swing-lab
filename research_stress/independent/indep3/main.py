import os
from sim import *
PER={'2000-2026':('2000-01-03','2026-12-16'),'2000-2010':('2000-01-03','2010-12-31'),'2011-2020':('2011-01-01','2020-12-31'),'2021-2026':('2021-01-01','2026-12-16')}
f=lambda s:{k:round(float(v),4) for k,v in s.items()}
def top(r,n,key): return sorted(r['trades']+r['open'],key=lambda t:-t[key])[:n]
def lab(t): return dict(ticker=str(T[t['j']]),buy=str(D[t['ein']]),sell=str(D[t['out']]) if t['why']!='open' else '未平倉',ret=round(t['ret'],4),contrib=round(t['contrib'],4),pnl=round(t['pnl']))
out={}
full=run(*PER['2000-2026'])
for nm,(s,e) in PER.items():
    r=run(s,e); st=stats(r['eq'],r['dates']); y=len(r['eq'])/250; R={}
    R['strategy']=f(st)|dict(round_trips=len(r['trades']),open_at_end=len(r['open']),skip=r['skip'],avg_invested=round(r['inv'],3),win_rate=round(np.mean([t['pnl']>0 for t in r['trades']]),3),avg_ret=round(np.mean([t['ret'] for t in r['trades']]),4),median_ret=round(float(np.median([t['ret'] for t in r['trades']])),4))
    R['spy']=f(spy(s,e)); R['ew']=f(ew(s,e)); R['ew_cost']=f(ew(s,e,.001))
    m=(full['dates']>=s)&(full['dates']<=e); R['slice_of_full_run']=f(stats(full['eq'][m],full['dates'][m]))
    R['top10']=[lab(t) for t in top(r,10,'contrib')]
    for key in ['contrib','ret','pnl']:
        q={}
        for n in [1,3,5,10]:
            tt=top(r,n,key); rr=run(s,e,frozen={(t['sig'],t['j']):t['out'] for t in tt})
            q[n]=round(float(stats(rr['eq'],rr['dates'])['cagr']),4)
            if key=='contrib':
                A_={(t['sig'],t['j'],t['out']) for t in r['trades']+r['open']}; B_={(t['sig'],t['j'],t['out']) for t in rr['trades']+rr['open'] if not t['frozen']}
                gone={(t['sig'],t['j'],t['out']) for t in tt}
                if B_!=A_-gone: q[f'diff{n}']=len(B_^(A_-gone))
        R['remove_by_'+key]=q
    q={}
    for n in [1,3,5,10]:
        E2=ENTRY.copy()
        for t in top(r,n,'contrib'): E2[t['sig'],t['j']]=False
        rr=run(s,e,E2); q[n]=round(float(stats(rr['eq'],rr['dates'])['cagr']),4)
    R['remove_refill']=q
    cs=[];md=[]
    for k in range(50):
        g=np.random.default_rng(k); rr=run(s,e,ENTRY&(g.random(ENTRY.shape)>=.1)); z=stats(rr['eq'],rr['dates']); cs.append(z['cagr']);md.append(z['mdd'])
    cs=np.array(cs); R['random_skip']=dict(min=round(cs.min(),4),p25=round(np.quantile(cs,.25),4),median=round(np.median(cs),4),p75=round(np.quantile(cs,.75),4),max=round(cs.max(),4),beat_spy=int((cs>spy(s,e)['cagr']).sum()),beat_ew=int((cs>ew(s,e)['cagr']).sum()),mdd_worst=round(min(md),4),mdd_best=round(max(md),4),all=[round(float(c),4) for c in cs])
    out[nm]=R; print(nm); print(json.dumps({k:v for k,v in R.items() if k!='top10'},ensure_ascii=False,default=float))
    
# sensitivities, full period
S={}; s,e=PER['2000-2026']
def add(n,r): S[n]=f(stats(r['eq'],r['dates']))|dict(trades=len(r['trades'])); print(n,S[n])
add('零成本',run(s,e,slip=0)); add('每邊0.2%',run(s,e,slip=.002)); add('不檢查跳空4%',run(s,e,gapmax=9))
add('初始資金500萬（看整股取整）',run(s,e,cap0=5e6))
import sim
lk=(pd.DataFrame(np.where(nt,np.nan,raw['close']*raw['volume'])).rolling(20,min_periods=15).mean().to_numpy()>=5e7)
add('加20日均成交值5000萬美元門檻',run(s,e,ENTRY&lk))
v50p=np.vstack([np.full((1,NT),np.nan),v50[:-1]])
with np.errstate(invalid='ignore'):
    add('50日均量不含當天',run(s,e,U&(C>hi60)&(V>1.5*v50p)&(C>M200)))
    add('創60日盤中新高(收盤>前60日最高價)',run(s,e,ENTRY&(C>winstat(shift(H,1),60,max_,54))))
    j_=raw['adj_close']/np.vstack([np.full((1,NT),np.nan),raw['adj_close'][:-1]])
rs0=sim.RS
sim.RS=AVG; add('同日候選改用成交值排序',run(s,e)); sim.RS=-rs0; add('同日候選改用強度低的先',run(s,e))
c=[]
for k in range(50):
    sim.RS=np.random.default_rng(k).random(C.shape); rr=run(s,e); c.append(stats(rr['eq'],rr['dates'])['cagr'])
S['同日候選隨機排序50次']=dict(min=round(min(c),4),median=round(float(np.median(c)),4),max=round(max(c),4),beat_spy=int((np.array(c)>spy(s,e)['cagr']).sum())); print(S['同日候選隨機排序50次'])
sim.RS=rs0
c=[]
for k in range(20):
    rr=run(D[np.searchsorted(D,s)+k],e); c.append(stats(rr['eq'],rr['dates'])['cagr'])
S['起始日往後移0到19天']=dict(min=round(min(c),4),median=round(float(np.median(c)),4),max=round(max(c),4)); print(S['起始日往後移0到19天'])
# trades touching suspicious jumps
R_=np.abs(CF[1:]/CF[:-1]-1); bad=np.argwhere(R_>.4); r=full
print('trades holding across |move|>40%:',[(str(T[t['j']]),str(D[t['ein']]),str(D[t['out']]),round(t['ret'],2),str(D[i+1])) for t in r['trades'] for i,j in bad if j==t['j'] and t['ein']<=i+1<t['out']+1])
print('entries in ten days after jump:',[(str(T[t['j']]),str(D[t['ein']]),round(t['ret'],2)) for t in r['trades'] for i,j in bad if j==t['j'] and 0<=t['sig']-(i+1)<60])
json.dump(dict(periods=out,sensitivity=S),open(os.environ['OUT'],'w'),ensure_ascii=False,indent=1,default=float)
