import pandas as pd,numpy as np
D='/home/claude/data/'
p=pd.read_csv(D+'prices.csv',parse_dates=['date']); print(p.groupby('stock_id').date.agg(['min','max','size'])); print(p.isna().sum()); print(p.duplicated(['stock_id','date']).sum(), (p[['open','high','low','close']]<=0).sum().to_dict())
q=p.pivot(index='date',columns='stock_id'); c=q['close'];o=q['open']
print(c[c.isna().any(axis=1)]); 
a=pd.read_csv(D+'corporate_actions.csv',parse_dates=['date'])
for s in ['0050','00631L','TAIEX']:
    f=pd.Series(1.,c.index)
    for r in a[a.stock_id==s].itertuples(): f[f.index<r.date]*=r.after_price/r.before_price
    x=(c[s]*f).dropna(); r=x.pct_change(); print(s,r[abs(r)>(.09 if s!='00631L' else .15)])
    b=p[p.stock_id==s]; print('ohlc bad',((b.open>b.high+1e-6)|(b.open<b.low-1e-6)|(b.close>b.high+1e-6)|(b.close<b.low-1e-6)).sum())
    gap=((o[s]*f)/(x.shift())-1); print(gap[abs(gap)>.08])
r0=(c['0050']/c['0050'].shift()-1)
# large gaps vs index
e=pd.read_csv(D+'etf.csv.gz',parse_dates=['date']); e=e[e.ticker.isin(['QQQ','SPY','IWM','SMH','DIA'])]
print(e.groupby('ticker').date.agg(['min','max','size'])); print(e.isna().sum())
for t,g in e.groupby('ticker'):
    r=g.set_index('date').close.pct_change(); r2=g.set_index('date').adj_close.pct_change(); print(t,r[abs(r)>.13].to_dict(), (r2-r).abs().max(), ((g.open/g.close.shift()-1).abs()).max(), (g.open<=0).sum())
rt=pd.read_csv(D+'rates.csv.gz',parse_dates=['date']);print(rt.tail(3),rt.dtb3.isna().sum())
