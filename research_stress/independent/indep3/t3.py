from sim import *
n=U[506:].sum(0); f=[D[np.flatnonzero(has[:,j])[0]] for j in range(NT)]
print(' '.join(f'{T[j]}:{f[j][2:4] if f[j]>"1998-01-10" else ""}' for j in range(NT) if n[j]>0))
r=run('2000-01-03','2026-12-16'); j=list(T).index('SDS'); print(n[j],f[j],[(str(D[t['ein']]),str(D[t['out']]),round(t['ret'],3)) for t in r['trades'] if t['j']==j])
