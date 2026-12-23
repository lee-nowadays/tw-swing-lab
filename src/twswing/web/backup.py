"""你自己輸入的資料（持倉、明細、賣出紀錄、網站設定）每天匯出一份（12/23 審查：以前只存在 Neon，沒有備份）。

    python -m twswing.web.backup export backup.json          # 匯出（workflow 會再用 7z 加密）
    python -m twswing.web.backup restore backup.json --yes   # 還原：只在持倉、明細、賣出紀錄都是空的時候寫回

行情、燈號、回測這些每天會重算的不備份；kv 只留小的（使用者設定、模擬帳戶設定、推播訂閱等）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from sqlalchemy import DateTime, func, select

from twswing.web import db

USER_TABLES = ("holdings", "holding_entries", "trades")
KV_MAX_BYTES = 200_000  # 大的 kv（回測、儀表板、選股表）是算出來的，不備份


def _rows(engine, table) -> list[dict]:
    df = db.read_df(engine, select(table))
    return json.loads(df.to_json(orient="records", date_format="iso", force_ascii=False))


def export(engine) -> dict:
    out = {"exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tables": {}, "kv": {}}
    for name in USER_TABLES:
        out["tables"][name] = _rows(engine, getattr(db, name))
    for r in _rows(engine, db.kv):
        if len(json.dumps(r.get("value"), ensure_ascii=False)) <= KV_MAX_BYTES:
            out["kv"][r["key"]] = r.get("value")
    return out


def restore(engine, data: dict) -> dict:
    """持倉、明細、賣出紀錄都是空的才寫回（不會蓋掉現有的）；kv 只補資料庫裡沒有的鍵。"""
    with engine.connect() as conn:
        counts = {n: conn.execute(select(func.count()).select_from(getattr(db, n))).scalar() for n in USER_TABLES}
    if any(counts.values()):
        raise RuntimeError(f"資料庫裡已經有資料（{counts}），不還原，免得蓋掉")
    done = {}
    for name in USER_TABLES:
        rows = data["tables"].get(name) or []
        if rows:
            table = getattr(db, name)
            cols = {c.name: c for c in table.columns}
            clean = []
            for r in rows:
                row = {k: v for k, v in r.items() if k in cols}
                for k, c in cols.items():
                    if row.get(k) is not None and isinstance(c.type, DateTime):
                        row[k] = datetime.fromisoformat(str(row[k]).replace("Z", "+00:00"))
                clean.append(row)
            with engine.begin() as conn:
                conn.execute(table.insert(), clean)
        done[name] = len(rows)
    have = set(db.read_df(engine, select(db.kv.c.key))["key"])
    added = [k for k in data.get("kv", {}) if k not in have]
    for k in added:
        db.set_kv(engine, k, data["kv"][k])
    done["kv"] = len(added)
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="備份／還原你自己輸入的資料")
    ap.add_argument("action", choices=["export", "restore"])
    ap.add_argument("path")
    ap.add_argument("--yes", action="store_true", help="還原時確定要寫進資料庫")
    args = ap.parse_args(argv)
    engine = db.get_engine()
    if args.action == "export":
        data = export(engine)
        with open(args.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        print("已匯出：" + "、".join(f"{k} {len(v)} 筆" for k, v in data["tables"].items()) + f"、設定 {len(data['kv'])} 項")
        return 0
    if not args.yes:
        print("還原會寫進資料庫，確定的話加 --yes")
        return 2
    with open(args.path, encoding="utf-8") as f:
        print(restore(engine, json.load(f)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
