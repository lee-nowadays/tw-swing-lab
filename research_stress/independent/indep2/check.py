from core import *
u,q=load_us()
for t in ['SPY','QQQ','IWM','DIA','SMH','^NDX','^GSPC','^IXIC','SSO','QLD']:
    g=u[t]; on,i,r=legs(g)
    x=pd.DataFrame(dict(on=on,i=i,r=r),index=g.index)
    print(t,'zero gap share',round((abs(on)<1e-7).mean(),3),'open outside H/L',int(((g.open>g.high*1.0005)|(g.open<g.low*.9995)).sum()),'\n',x.loc[x.on.abs().nlargest(4).index].round(3).to_string(header=False))
    print(' max|r|',x.r.abs().nlargest(3).round(3).to_dict(), 'maxgap days',int(pd.Series(g.index).diff().dt.days.max()), 'adj/close last',float(g.adj_close.iloc[-1]/g.close.iloc[-1]))
w=load_tw()
for k,g in w.items():
    print(k,g.index[0],g.index[-1],len(g),g[['open','close']].isna().sum().tolist(),(g[['open','close','volume']]<=0).sum().tolist(),'dups',g.index.duplicated().sum())
    print(g.ac.pct_change().abs().nlargest(6).to_dict()); print((g.ao/g.ac.shift()-1).abs().nlargest(6).to_dict())
i=w['0050'].index
for k in w: print(k, len(i.symmetric_difference(w[k].index)), list(i.symmetric_difference(w[k].index)[:5]))
a=w['0050'].ac.pct_change();b=w['00631L'].ac.pct_change();z=(b-2*a).dropna();print('631L-2x0050 biggest',z.abs().nlargest(8).to_dict(),'beta',np.polyfit(a.dropna(),b.reindex(a.dropna().index).fillna(0),1))
