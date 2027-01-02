import time, sys
from datetime import date
sys.path.insert(0,"src")
from twswing.web import revenue_fill as rf
seen={}
for y,m in rf.due_months(date(2027,1,2),set()):
    out=[]
    for k in rf.MARKETS:
        try:
            raw=rf.download(rf.URL.format(market=k,roc=y-1911,month=m)); d=rf.parse_file(raw,y,m); out.append(f"{k} {len(d)} 去年同月 {int(d.revenue_last_year.notna().sum())} 第一列年月 {raw.decode('utf-8-sig').splitlines()[1].split(',')[1]}")
        except Exception as e: out.append(f"{k} ERR {repr(e)[:120]}")
        time.sleep(rf.PAUSE)
    print(y,m,out,flush=True)
