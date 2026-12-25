"""報告用圖（只用彙總數字）。"""
import json, sys
from pathlib import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, numpy as np
from matplotlib import font_manager as fm
from matplotlib.colors import LinearSegmentedColormap
H=Path(__file__).parent; O=Path(sys.argv[1]); O.mkdir(exist_ok=True,parents=True)
fm.fontManager.addfont("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc")
plt.rcParams.update({"font.family":"WenQuanYi Zen Hei","axes.unicode_minus":False,"font.size":11,"axes.spines.top":False,"axes.spines.right":False,"axes.spines.left":False,"axes.edgecolor":"#cccccc","text.color":"#191919","axes.labelcolor":"#666666","xtick.color":"#666666","ytick.color":"#666666"})
BL,OR="#257de0","#f47230"
def R(v):
    return str(int(np.sign(v)*np.floor(abs(v)+.5)))
def save(f,n): f.savefig(O/n,dpi=170,bbox_inches="tight",facecolor="white"); plt.close(f)
# 1 每年
y=list(range(2015,2027)); r=[-4.9,24.9,39.8,-3.2,53.4,52.4,62.2,-27.3,51.1,59.0,56.7,42.7]; b=[-4.9,19.7,18.1,-4.9,33.5,31.1,21.9,-21.4,27.5,48.6,36.9,34.5]
f,a=plt.subplots(figsize=(8.6,3.5)); x=np.arange(12); w=.36
a.bar(x-w/2-.02,r,w,color=BL,label="照規則"); a.bar(x+w/2+.02,b,w,color=OR,label="0050 一直抱")
for i in range(12):
    for dx,v in((-w/2-.02,r[i]),(w/2+.02,b[i])): a.text(i+dx,v+(1.5 if v>=0 else -1.5),R(v),ha="center",va="bottom" if v>=0 else "top",fontsize=8,color="#444")
a.set_xticks(x,[str(i) for i in y]); a.axhline(0,color="#999",lw=.8); a.set_yticks([]); a.set_ylim(-38,76); a.legend(frameon=False,loc="upper left",ncol=2); a.tick_params(length=0); a.spines["bottom"].set_visible(False)
save(f,"1-每年.png")
# 2 大跌
ev=[("台股 2020",-37.3,-28.2),("台股 2022",-38.4,-32.9),("台股 2024–25",-38.6,-26.5),("台股 2026（未確認落底）",-45.2,-27.5),("台股 2007–08（模擬）",-64.7,-55.8),("美股 S&P 500 2000–02",-57,-48),("美股 S&P 500 2007–09",-63,-55),("那斯達克100 2000–02",-92,-83),("那斯達克100 2007–09",-66,-53)][::-1]
f,a=plt.subplots(figsize=(8.6,4.1))
for i,(n,p,q) in enumerate(ev):
    a.plot([p,q],[i,i],color="#cccccc",lw=2,zorder=1); a.scatter(q,i,s=75,color=OR,zorder=3,edgecolor="white",lw=1.5,label="一直抱（0050 或美股 1 倍）" if i==0 else None); a.scatter(p,i,s=75,color=BL,zorder=3,edgecolor="white",lw=1.5,label="照規則" if i==0 else None)
    a.text(p-2,i,R(p)+"%",ha="right",va="center",fontsize=9); a.text(q+2,i,R(q)+"%",ha="left",va="center",fontsize=9)
a.set_yticks(range(len(ev)),[e[0] for e in ev]); a.set_xlim(-102,-15); a.set_xticks([-100,-80,-60,-40,-20],["-100%","-80%","-60%","-40%","-20%"]); a.grid(axis="x",color="#eee"); a.set_axisbelow(True); a.tick_params(length=0)
h,l=a.get_legend_handles_labels(); a.legend(h[::-1],l[::-1],frameon=False,loc="lower center",bbox_to_anchor=(.4,1.0),ncol=2)
save(f,"2-大跌.png")
# 3 參數
import re
t=(H/"out/famA.md").read_text().split("### A1 熱圖")[1].split("\n\n")[0]
rows=[l for l in t.split("\n") if re.match(r"\| \d+ \|",l)]
M=np.array([[float(re.match(r"\s*([\d.]+)",c).group(1)) for c in l.split("|")[2:8]] for l in rows]); N=[l.split("|")[1].strip() for l in rows]
f,a=plt.subplots(figsize=(6.6,4.5)); cm=LinearSegmentedColormap.from_list("b",["#eaf2fc","#7fb3ee","#1a5fb0"])
a.imshow(M,cmap=cm,aspect="auto",vmin=19,vmax=31)
for i in range(M.shape[0]):
    for j in range(6): a.text(j,i,f"{M[i,j]:.1f}",ha="center",va="center",fontsize=9.5,color="white" if M[i,j]>27.5 else "#191919")
a.set_xticks(range(6),[f"±{k}%" for k in range(6)]); a.set_yticks(range(len(N)),[f"{n} 日" for n in N]); a.set_xticks(np.arange(-.5,6),minor=True); a.set_yticks(np.arange(-.5,len(N)),minor=True); a.grid(which="minor",color="white",lw=2); a.tick_params(which="both",length=0); a.spines["bottom"].set_visible(False)
i=N.index("200"); a.add_patch(plt.Rectangle((1.5,i-.5),1,1,fill=False,ec=OR,lw=3.5,zorder=10,clip_on=False)); a.set_xlabel("緩衝"); a.set_ylabel("均線天數")
save(f,"3-參數.png")
# 4 模擬
f,a=plt.subplots(figsize=(7.6,2.9)); L=["每年 18%\n（過去這 12 年）","每年 10%","每年 5%","持平 0%","每年 -5%"]; v=[11,41,63,79,89]
a.barh(range(5),v,color=BL,height=.55); [a.text(q+1.2,k,f"{q}%",va="center") for k,q in enumerate(v)]
a.set_yticks(range(5),L); a.invert_yaxis(); a.set_xlim(0,100); a.set_xticks([]); a.axvline(50,color="#999",lw=1,ls=(0,(4,3))); a.text(50.8,-.62,"一半機會",fontsize=9,color="#666"); a.tick_params(length=0); a.spines["bottom"].set_visible(False); a.set_title("假設 0050 長期報酬是…，照規則十年後輸給 0050 的機會",fontsize=11,loc="left",color="#666",pad=22)
save(f,"4-模擬.png")
