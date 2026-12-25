from sim import *
s,e='2000-01-03','2026-12-16'; r=run(s,e); key=lambda t:(str(T[t['j']]),str(D[t['sig']]),str(D[min(t['out'],ND-1)]))
top=sorted(r['trades']+r['open'],key=lambda t:-t['contrib'])[:10]
rr=run(s,e,frozen={(t['sig'],t['j']):t['out'] for t in top})
a={key(t) for t in r['trades']+r['open']}; b={key(t) for t in rr['trades']+rr['open']}
print(a-b,b-a, rr['skip'])
def dd(eq,d):
    x=eq/np.maximum.accumulate(eq)-1; i=x.argmin(); p=eq[:i+1].argmax(); return x[i],d[p],d[i]
print('dd full',dd(r['eq'],r['dates'])); m=r['dates']<'2021-01-01'; print('dd <2021',dd(r['eq'][m],r['dates'][m]))
g=[t for t in r['trades'] if T[t['j']]=='GME' and t['ein']==list(D).index('2021-01-22')]; print(key(g[0]),g[0]['ret'])
q=run(s,e,frozen={(g[0]['sig'],g[0]['j']):g[0]['out']}); print('no GME',stats(q['eq'],q['dates']),dd(q['eq'],q['dates']))
for a_,b_ in [('2000-01-03','2010-12-31'),('2011-01-01','2020-12-31'),('2021-01-01','2026-12-16')]:
    z=run(a_,b_); print(dd(z['eq'],z['dates']))
x=pd.Series(r['eq'],r['dates']); print(x[[d for d in r['dates'] if '2021-01-15'<=d<='2021-02-12']].round().to_dict())
yr=x.groupby(x.index.str[:4]).last(); print((yr/yr.shift(fill_value=5e5)-1).round(3).to_dict())
sp=pd.Series(SPY,D); sp=sp[sp.index>='1999-12-31'].groupby(lambda z:z[:4]).last(); print(sp.pct_change().round(3).to_dict())
