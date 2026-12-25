import sys; sys.dont_write_bytecode=True
from rlib import *
import warnings; warnings.filterwarnings("ignore")
T,A2,A1=tw_data(); N=len(T); z=np.zeros(N); one=np.ones(N,bool)
def sw(T,k,n=200,b=.02):
    OFF={"R0":((1,0),(0,1)),"P2":((.5,.5),(0,.5)),"P3":((1,0),(0,0)),"P1":((.5,.5),(0,1))}
    on,off=OFF[k]; s=S(T,n,b); return pack(np.where(s,on[0],off[0]),np.where(s,on[1],off[1]),~np.isnan(ma(T,n)))
def bh(n): return np.column_stack([np.zeros(n),np.ones(n)])
def mm(r,a=None,b=None): m=metrics(cut(r,a,b)); return m["cagr"],m["mdd"]
