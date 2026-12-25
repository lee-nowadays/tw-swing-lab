import json,sys
r=json.load(open('results_tw.json'))
f=lambda m:f"{m['cagr']*100:5.1f}/{m['mdd']*100:6.1f}"
print(r['falls'])
for k,v in r['ref'].items(): print(f"{k:8s} 全{f(v['full'])} 選{f(v['sel'])} 驗{f(v['val'])} sh{v['full']['sharpe']:.2f} 套{v['full']['underwater_days']} 年{v['trades_per_year']:.1f} 跌",[round(x*100,1) for x in v['falls']])
for k,L in r['versions'].items():
    for i,v in enumerate(L):
        if i and '-a' not in sys.argv: continue
        print(f"{k:4s}{v['name'][:14]:8s} 全{f(v['full'])} 多{v['full']['edge']*100:5.1f} 選{f(v['sel'])} 多{v['sel']['edge']*100:5.1f} 驗{f(v['val'])} 多{v['val']['edge']*100:5.1f} sh{v['full']['sharpe']:.2f} 套{v['full']['underwater_days']} 年{v['trades_per_year']:.1f} 跌",[round(x*100,1) for x in v['falls']])
