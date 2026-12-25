from common import *
# ambiguities: 250-high with strict warm-up; sizing at prev close; P13 threshold rebalance n/a
rows=[]
import rlib
base=metrics(simulate(p_peak(T),A2,A1)[0]); print('P9',base['cagr'],base['mdd'])
# strict 2-week check: number of US rows with bad open
for tk in("QQQ","SPY","IWM","SMH","DIA"):
    d=pd.read_csv(DATA/"etf.csv.gz"); d=d[d.ticker==tk]; print(tk,((d.open<=0)|d.open.isna()).sum(),d.date.duplicated().sum(),((d.close/d.close.shift()-1).abs()>.2).sum())
# US by gate w/ start 2010 and 2003 (excluding dotcom)
for a in ("2003-01-01","2010-01-01"):
    o=[]
    for tk in ("QQQ","SPY","IWM","SMH","DIA"):
        t,x2,x1=us_data(tk); t.index=t.index.astype(str); q=[metrics(cut(simulate(sw(t,k),x2,x1,US_COST)[0],a)) for k in("R0","P2")]
        o.append((tk,round((q[1]['mdd']-q[0]['mdd'])*100,1),round((q[1]['cagr']-q[0]['cagr'])*100,1)))
    print(a,o)
