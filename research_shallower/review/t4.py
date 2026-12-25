from common import *
import json
f=lambda x:round(x*100,1); rows=[]
for tk in "QQQ SPY IWM SMH DIA ^NDX ^GSPC ^IXIC ^RUT MDY SOXX RSP XLB XLE XLF XLI XLK XLP XLU XLV XLY".split():
    t,a2,a1=us_data(tk); t.index=t.index.astype(str); g=lambda W:simulate(W,a2,a1,US_COST)[0]
    a,c,b=g(sw(t,"R0")),g(sw(t,"P2")),g(bh(len(t))); A,C,B=metrics(a),metrics(c),metrics(b)
    fr={"x":[(w,mix(a,b,w,.002)) for w in (0,.25,.5,.75,1)],"y":[(w,mix(a,None,w,.001)) for w in (0,.2,.4,.6,.7,.8,.9,1)]}
    rows.append((tk,t.index[0],f(A['cagr']),f(A['mdd']),f(C['cagr']),f(C['mdd']),f(B['cagr']),f(B['mdd']),f(C['mdd']-A['mdd']),f(C['cagr']-A['cagr']),f(C['cagr']-B['cagr']),f(C['cagr']-at_same_mdd(fr,C['mdd']))))
d=pd.DataFrame(rows,columns="tk from R0c R0m P2c P2m Bc Bm shal dc vsB edge".split()); print(d.to_string())
print('gate4 pass',((d.shal>=10)&(d.dc>=-3)).sum(),len(d),'edge>0',(d.edge>0).sum(),'edge>=1',(d.edge>=1).sum(),'beats1x',(d.vsB>0).sum())
