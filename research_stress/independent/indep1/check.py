import pandas as pd,numpy as np,runpy,io,contextlib
with contextlib.redirect_stdout(io.StringIO()): g=runpy.run_path('run.py')
O,C,dates,tx,h0,e0,eb,sw,sig=[g[k] for k in ['O','C','dates','tx','h0','e0','eb','sw','sig']]
# 1. closed-form product cross-check of R0
b=.000855+.001; s=b+.001; v=1/(1+b); a=1; h=0
for t in sw+[None]:
    v*= (O[t,h] if t else C[-1,h])/O[a,h]
    if t: v*=(1-s)/(1+b); h=1-h; a=t
print('final',v,e0[-1])
# 2. window check via equity ratios close-to-close
Y=lambda s,z:(dates[z]-dates[s]).days/365.25
for ys in (3,5):
    d=[]
    for i in range(1,len(dates)):
        q=dates[i]+pd.DateOffset(years=ys)
        if q>dates[-1]:break
        z=dates.searchsorted(q,side='right')-1
        d.append(((e0[z]/e0[i])**(1/Y(i,z))-(eb[z]/eb[i])**(1/Y(i,z)),dates[i]))
    print(ys,len(d),min(d),sum(x[0]<=0 for x in d))
# 3. data sanity
r=pd.DataFrame(C,dates).pct_change(); i=pd.Series(tx,dates).pct_change()
print((r[1]-2*r[0]).describe(), (r[1]-2*r[0]).abs().nlargest(8)); print((r[0]-i).abs().nlargest(8)); print(set(dates.dayofweek))
print('nearest to band');
ma=pd.Series(tx).rolling(200).mean().values
for t in sw: print(dates[t-1].date(), round(tx[t-1]/ma[t-1]-1,4))
# 4. alternative conventions
st=g['st']
P=g['P']; e=e0
for k,(a,z) in P.items():
  if a:
    y=(dates[z]-dates[a+1]).days/365.25
    print(k,'CAGR from first day in period: R0',(e0[z]/e0[a+1])**(1/y)-1,'0050',(eb[z]/eb[a+1])**(1/y)-1)
# mdd dates
dd=e0/np.maximum.accumulate(e0)-1; t=dd.argmin(); print('R0 MDD', dates[e0[:t+1].argmax()].date(),dates[t].date())
import json
R=json.load(open('results.json')); 
c=[x for x in R['3']['cells']]
b=[x for x in c if x['n']==200 and x['band']==.02][0]; print(b)
print([(x['n'],x['band'],round(x['full']['CAGR'],4),round(x['full']['Sharpe'],3)) for x in sorted(c,key=lambda x:-x['full']['CAGR'])[:5]])
print('le0050 2022',[(x['n'],x['band']) for x in c if x['2022_end']['CAGR']<=R['1']['0050']['2022_end']['CAGR']])
for n in (175,200,225): print(n,[(round(x['full']['CAGR']*100,1),round(x['full']['MDD']*100,1),round(x['full']['Sharpe'],3)) for x in c if x['n']==n])
