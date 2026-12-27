import json,sys
for f in sys.argv[1:]:
    d=json.load(open(f)); segs=list(d['segments'])+['all']
    for n,o in d['results'].items():
        print(f"\n{n}  分年{o['by_year']}")
        for q in segs:
            z=o[q]
            if 'c2' not in z: print('  ',q,z); continue
            v=z.get('vs',{})
            print(f"  {q:5} n{z['trades']} 投{z['invested']}% 每筆{z['per_trade']} t{z['t']} 勝{z['win']} +{z['avg_win']}/{z['avg_loss']} | c2 年{z['c2']['cagr']} 回{z['c2']['mdd']} 夏{z['c2']['sharpe']} | 滑.2 年{z['slip2']['cagr']} 日{z['slip2']['day_mean']} | 全費 年{z['full']['cagr']} | Δ夏{v.get('d_sharpe')} p{v.get('p_sharpe')} Δ日{v.get('d_mean')} p{v.get('p_mean')}")
