import numpy as np, pandas as pd, json
D='/home/claude/data/'
p=pd.read_csv(D+'prices.csv',dtype={'stock_id':str},parse_dates=['date'])
ca=pd.read_csv(D+'corporate_actions.csv',dtype={'stock_id':str},parse_dates=['date'])
T=p[p.stock_id=='TAIEX'].set_index('date').sort_index()
dates=T.index; N=len(dates); tx=T.close.values
O=np.full((N,2),np.nan); C=np.full((N,2),np.nan); IDS=['0050','00631L']; chk={}
for j,s in enumerate(IDS):
    g=p[p.stock_id==s].set_index('date').sort_index(); raw=g.copy(); f=pd.Series(1.0,g.index)
    for r in ca[ca.stock_id==s].itertuples():
        f[f.index<r.date]*=r.after_price/r.before_price
        prev=raw.close[raw.index<r.date].iloc[-1]
        if abs(prev/r.before_price-1)>1e-3: chk.setdefault('ca_mismatch',[]).append((s,str(r.date.date()),prev,r.before_price))
    ok=(g.volume>0)&(g.open>0)
    O[:,j]=(g.open*f).where(ok).reindex(dates).values
    C[:,j]=(g.close*f).where(g.close>0).reindex(dates).ffill().values
    r=pd.Series(C[:,j],dates).pct_change(); chk[s+'_ret_range']=[float(r.min()),str(r.idxmin().date()),float(r.max()),str(r.idxmax().date())]
    oc=np.abs(O[:,j]/C[:,j]-1); chk[s+'_max_open_close_gap']=float(np.nanmax(oc))
chk['max_calendar_gap_days']=int(np.diff(dates.values).max()/np.timedelta64(1,'D'))
COMM=.001425*.6; TAX=.001
def signal(n,b):
    """state after the close of each day; 0=0050, 1=00631L"""
    ma=pd.Series(tx).rolling(n).mean().values; s=np.zeros(N,int); cur=0
    for t in range(N):
        if t>=n-1:
            if tx[t]>ma[t]*(1+b): cur=1
            elif tx[t]<ma[t]*(1-b): cur=0
        s[t]=cur
    return s
def target(sig,d=0):
    """wanted holding during day t (index 0 unused)"""
    w=np.zeros(N,int); w[1+d:]=sig[:N-1-d]; return w
def sim(w,slip=.001,start=0,end=N-1):
    """start = day with cash only; trades at opens from start+1. returns equity(start..end), held"""
    b=COMM+slip; sl=COMM+slip+TAX
    eq=np.empty(end-start+1); eq[0]=1; held=np.full(end-start+1,-1); cash=1.; h=-1; sh=0.
    for t in range(start+1,end+1):
        k=w[t]
        if k!=h and O[t,k]==O[t,k] and (h<0 or O[t,h]==O[t,h]):
            if h>=0: cash=sh*O[t,h]*(1-sl)
            sh=cash/(O[t,k]*(1+b)); h=k; cash=0
        eq[t-start]=sh*C[t,h] if h>=0 else cash
        held[t-start]=h
    return eq,held
def mix(wt,slip=.001):
    b=COMM+slip; sl=b+TAX; q=np.zeros(2); eq=np.empty(N); eq[0]=1; tgt=np.array([1-wt,wt])
    me=np.append(dates.month[1:]!=dates.month[:-1],False)
    for t in range(1,N):
        if t==1: q=tgt/(1+b)/O[1]
        if me[t] and 0<wt<1:
            v=q*C[t]; V=v.sum(); E=V
            for _ in range(30):
                d=tgt*E-v; E=V-np.clip(d,0,None).sum()*b-np.clip(-d,0,None).sum()*sl
            q=tgt*E/C[t]
        eq[t]=q@C[t]
    return eq
def ix(a): return int(dates.searchsorted(pd.Timestamp(a)))
P={'full':(0,N-1),'2015_2021':(0,ix('2022-01-01')-1),'2022_end':(ix('2022-01-01')-1,N-1)} # (base index, last index)
def st(eq,per):
    a,z=P[per]; e=eq[a:z+1]; r=e[1:]/e[:-1]-1; y=(dates[z]-dates[a]).days/365.25
    return dict(CAGR=(e[-1]/e[0])**(1/y)-1,MDD=(e/np.maximum.accumulate(e)-1).min(),Sharpe=r.mean()/r.std(ddof=1)*250**.5)
S=lambda eq:{k:st(eq,k) for k in P}
def frac(h,per): a,z=P[per]; return float((h[a+1:z+1]==1).mean())
R={'data_checks':chk,'last_date':str(dates[-1].date()),'n_days':N}
sig=signal(200,.02); w0=target(sig); e0,h0=sim(w0); eb,_=sim(np.zeros(N,int)); el,_=sim(np.ones(N,int))
sw=[t for t in range(2,N) if h0[t]!=h0[t-1]]
R['1']={'R0':S(e0),'0050':S(eb),'00631L':S(el),'frac_00631L':{k:frac(h0,k) for k in P},
 'n_switch':len(sw),'switches':[{'signal':str(dates[t-1].date()),'trade':str(dates[t].date()),'to':IDS[h0[t]],'as_scheduled':bool(w0[t]!=w0[t-1])} for t in sw]}
R['2']={k:dict(weight=frac(h0,k),**st(mix(frac(h0,k)),k)) for k in P}
# fresh start at sub-period, R0 re-run as sensitivity: signal known, buy next open
cells=[]; 
for n in [50,75,100,125,150,175,200,225,250,275,300]:
    for b in [0,.01,.02,.03,.04,.05]:
        e,h=sim(target(signal(n,b))); c={'n':n,'band':b,'switches':int((h[2:]!=h[1:-1]).sum()),**S(e)}
        c['frac']={k:frac(h,k) for k in P}; c['mix']={k:st(mix(c['frac'][k]),k) for k in P}; cells.append(c)
B=R['1']['0050']; cnt={}
for k in P:
    cnt[k]={'CAGR<=0050':sum(c[k]['CAGR']<=B[k]['CAGR'] for c in cells),'Sharpe<0050':sum(c[k]['Sharpe']<B[k]['Sharpe'] for c in cells),
    'MDD>10pt deeper':sum(c[k]['MDD']<B[k]['MDD']-.10 for c in cells),'MDD<-50%':sum(c[k]['MDD']<-.5 for c in cells),
    'MDD either':sum(c[k]['MDD']<B[k]['MDD']-.10 or c[k]['MDD']<-.5 for c in cells),
    'CAGR<=mix':sum(c[k]['CAGR']<=c['mix'][k]['CAGR'] for c in cells),'Sharpe<=mix':sum(c[k]['Sharpe']<=c['mix'][k]['Sharpe'] for c in cells),'cells':len(cells)}
    for m in ['CAGR','MDD','Sharpe']:
        v=sorted(c[k][m] for c in cells); cnt[k][m+'_min_med_max']=[v[0],float(np.median(v)),v[-1]]; cnt[k][m+'_R0_rank_desc']=1+sum(x>st(e0,k)[m] for x in v)
R['3']={'counts':cnt,'cells':cells}
yr={}
for y in range(2015,2027):
    i=np.where(dates.year==y)[0]; a=max(i[0]-1,0); yr[y]={n:e[i[-1]]/e[a]-1 for n,e in [('R0',e0),('0050',eb),('00631L',el)]}
R['4']=yr
R['5']={}
for d in range(11):
    e,h=sim(target(sig,d)); x=st(e,'full'); R['5'][d]={'CAGR':x['CAGR'],'MDD':x['MDD']}
R['6']={}
for s in [.001,.003,.005,.01,.02]:
    R['6'][f'{s:.1%}']={'R0':st(sim(w0,s)[0],'full')['CAGR'],'0050':st(sim(np.zeros(N,int),s)[0],'full')['CAGR']}
seg=[];t=1
while t<N:
    if h0[t]==1:
        u=t
        while u<N and h0[u]==1:u+=1
        px=lambda j:(O[u,j] if u<N else C[N-1,j])/O[t,j]
        seg.append(dict(a=t,b=u,entry=str(dates[t].date()),exit=str(dates[u].date()) if u<N else 'open',ret_L=px(1)-1,ret_0050=px(0)-1,excess_log=float(np.log(px(1)/px(0))))); t=u
    else:t+=1
so=sorted(seg,key=lambda s:-s['excess_log']); R['7']={'segments':seg,'replace':{}}
w=h0.copy(); w[0]=0
for k in range(5):
    if k: w[so[k-1]['a']:so[k-1]['b']]=0
    R['7']['replace'][k]={'CAGR':st(sim(w)[0],'full')['CAGR'],'removed':so[k-1]['entry'] if k else None}
hh=h0[1:]; cs=[];ss=[]
for k in range(1,N-1):
    w=np.r_[0,np.roll(hh,k)]; x=st(sim(w)[0],'full'); cs.append(x['CAGR']); ss.append(x['Sharpe'])
cs=np.array(cs);ss=np.array(ss);x=st(e0,'full')
R['8']={'n_shifts':len(cs),'pct_CAGR':float((cs<x['CAGR']).mean()),'pct_Sharpe':float((ss<x['Sharpe']).mean()),'CAGR_5_50_95_max':[*np.percentile(cs,[5,50,95,100])],'Sharpe_5_50_95_max':[*np.percentile(ss,[5,50,95,100])]}
R['9']={}
for ys in (3,5):
  for lab,s0 in (('all_starts',0),('from_200th_close',199)):
    A=[]
    for s in range(s0,N-1):
        q=dates[s]+pd.DateOffset(years=ys)
        if q>dates[-1]: break
        z=int(dates.searchsorted(q,side='right'))-1
        ra=sim(w0,start=s,end=z)[0][-1]; rb=sim(np.zeros(N,int),start=s,end=z)[0][-1]; Y=(dates[z]-dates[s]).days/365.25
        A.append((ra**(1/Y)-1,rb**(1/Y)-1))
    A=np.array(A); d=A[:,0]-A[:,1]
    R['9'][f'{ys}y_{lab}']=dict(windows=len(A),share_le=float((d<=1e-12).mean()),share_tie=float((abs(d)<=1e-12).mean()),diff_min=float(d.min()),diff_median=float(np.median(d)),rule_neg=float((A[:,0]<0).mean()),last_start=str(dates[s-1].date()))
json.dump(R,open('/home/claude/scratch/indep1/results.json','w'),ensure_ascii=False,indent=1,default=lambda o:o.item())
pd.DataFrame(dict(date=dates,R0=e0,b0050=eb,l00631L=el,held=h0)).to_csv('/home/claude/scratch/indep1/equity.csv',index=False)
q=dict(R); q['3']={'counts':cnt}
print(json.dumps(q,default=lambda o:round(o.item(),4) if hasattr(o,'item') else str(o),ensure_ascii=False))
