import sys; sys.path.insert(0,'/home/claude/indep')
from main import *
T=["| 版本 | 全期 CAGR | MDD | 交易天 | 套牢天 | 15-21 CAGR | MDD | 交易 | 套牢 | 22-26 CAGR | MDD | 交易 | 套牢 | 2020 | 2022 | 2024-25 | 2026 | 四段平均 |","|"+"---|"*18]
for k,W in V.items():
    a,b,c,L,_,_=row(k,W); f=lambda s:f"{s['cagr']:.2f} | {s['mdd']:.2f} | {s['n']} | {s['uw']}"
    T.append(f"| {k} | {f(a)} | {f(b)} | {f(c)} | "+' | '.join(f'{x:.2f}' for x in L)+f" | {np.mean(L):.2f} |")
open('table.md','w').write('\n'.join(T)+'\n')
