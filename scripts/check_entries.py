"""只讀：持倉的股數、均價和明細加起來是不是一致。只印幾檔不一致，不印是哪一檔、也不印數字。"""
from sqlalchemy import select

from twswing.web import db, ledger

bad = 0
with db.get_engine().connect() as c:
    c = c.execution_options(postgresql_readonly=True)
    e = db.holding_entries
    for h in c.execute(select(db.holdings.c.id, db.holdings.c.shares, db.holdings.c.cost)).all():
        rows = [dict(r) for r in c.execute(select(e).where(e.c.holding_id == h.id).order_by(e.c.id)).mappings()]
        if not rows:
            continue
        try:
            r = ledger.derive(rows)
            ok = r["shares"] == h.shares and (r["cost"] is None or h.cost is None or abs(r["cost"] - h.cost) < 1e-3)
        except ValueError:
            ok = False
        bad += not ok
print(f"股數或均價和明細不一致的持倉：{bad} 檔")
