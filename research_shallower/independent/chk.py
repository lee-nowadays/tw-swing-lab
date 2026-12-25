import sys; sys.path.insert(0,'/home/claude/indep')
from main import *
for k in('R0','P2','P3'):
    for W in(V[k],[ONE]+V[k][:-1]):
        n=run(dt,O,C,W)[0][:'2021']; d=n/n.cummax()-1; print(k,d.idxmin().date(),round(100*d.min(),2), round(100*(n['2020-03-19']/n['2020-01-14']-1),2))
