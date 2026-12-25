import numpy as np, pandas as pd, glob
d=pd.concat([pd.read_csv(f,dtype={'ticker':str},keep_default_na=False,na_values=['']) for f in sorted(glob.glob('/home/claude/data/stocks/stocks_0*.csv.gz'))])
print(d.shape,d.ticker.nunique(),d.date.min(),d.date.max(),'dups',d.duplicated(['date','ticker']).sum()); print(d.isna().sum())
e=pd.read_csv('/home/claude/data/etf.csv.gz'); s=e[e.ticker=='SPY'].set_index('date'); print(e.ticker.unique(),s.index.min(),s.index.max())
print('dates not in SPY',sorted(set(d.date)-set(s.index))[:10],'SPY missing',len(set(s.index[s.index>='1999-01-01'])-set(d.date)))
W={k:d.pivot(index='date',columns='ticker',values=k) for k in ['open','high','low','close','adj_close','volume']}
idx=W['close'].index
np.savez('/home/claude/scratch/indep3/cache.npz',dates=idx.to_numpy().astype(str),cols=np.array(W['close'].columns,dtype=str),spy=(s.adj_close).reindex(idx).to_numpy(),spyo=(s.open*s.adj_close/s.close).reindex(idx).to_numpy(),**{k:v.to_numpy(float) for k,v in W.items()})
c=W['close'];a=W['adj_close']
print('nonpos',{k:int((v<=0).sum().sum()) for k,v in W.items()})
r=a.pct_change(fill_method=None)
x=r.stack(); print('big moves',(x.abs()>.5).sum()); print(x[(x>1)|(x<-.7)].to_string()[:4000])
last=c.apply(lambda s:s.last_valid_index()); print('ended early',(last<idx[-1]).sum()); print(last[last<idx[-1]].sort_values().to_string()[:2500])
n=c.notna(); gaps={k:int((~n[k])[n[k].idxmax():last[k]].sum()) for k in c}; print('gaps',{k:v for k,v in gaps.items() if v>0})
bad=(W['high']<W[['open','close'][0]]*0.999).sum().sum(),(W['low']>W['close']*1.001).sum().sum(); print('ohlc bad',bad)
print(n.sum(axis=1).iloc[[0,100,300,1500,3000,5000,-1]])
