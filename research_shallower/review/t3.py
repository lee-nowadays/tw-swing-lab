from common import *
import time,json
f=lambda x:round(x*100,1)
# grid P2 vs R0 (same n,b)
rB=simulate(bh(N),A2,A1)[0]; rows=[]
def lite(a,b): 
    return {"x":[(w,mix(a,b,w,.0047)) for w in (0,.25,.5,.75,1)],"y":[(w,mix(a,None,w,.0024)) for w in (0,.2,.4,.6,.7,.8,.9,1)]}
fl=[x for x in falls(T) if x[0]>"2016"]
for n in (20,40,60,100,120,150,175,200,225,250,300):
    for b in (0,.01,.02,.03):
        a,c=[simulate(sw(T,k,n,b),A2,A1)[0] for k in("R0","P2")]; A,C=metrics(a),metrics(c); fr=lite(a,rB)
        d=[window_ret(c,x,y)-window_ret(a,x,y) for x,y,_ in fl]
        rows.append((n,b,f(A['cagr']),f(A['mdd']),f(C['cagr']),f(C['mdd']),f(C['mdd']-A['mdd']),f(C['cagr']-A['cagr']),f(C['cagr']-.1836),f(C['cagr']-at_same_mdd(fr,C['mdd'])),f(np.mean(d)),f(min(d)),C['underwater_days']<=A['underwater_days']))
d=pd.DataFrame(rows,columns="n b R0c R0m P2c P2m shal dc vsB edge fallavg fallmin uw".split()); print(d.to_string())
g1=(d.shal>=10)&(d.fallavg>=5)&(d.fallmin>=-1); g2=(d.dc>=-6)&(d.vsB>0); g3=d.edge>=1
print('share g1 g2 g3 g6uw all',g1.mean(),g2.mean(),g3.mean(),d.uw.mean(),(g1&g2&g3).mean(),(g1&g2&g3&d.uw).mean()); print(d.edge.describe())
