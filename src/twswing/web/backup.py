"""你自己輸入的資料（持倉、明細、賣出紀錄、網站設定）每天匯出一份（12/23 審查：以前只存在 Neon，沒有備份）。

    python -m twswing.web.backup export backup.json          # 匯出（workflow 會再用 7z 加密）
    python -m twswing.web.backup restore backup.json --yes   # 還原：只在持倉、明細、賣出紀錄都是空的時候寫回（步驟見 docs/SETUP.md）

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
LOG_TABLES = ("overnight_days", "overnight_vote_days", "overnight_ai_days", "overnight_ai_picks", "attention_days")  # 隔日沖紙上記錄、注意股處置股名單：過了就補不回來。還原時各自空的才寫
PRIVATE_KV = ("money", "money_log")  # 資產頁的現金、信貸和每天的總數：備份檔放在公開的 repo，加密了也不放（不見了要自己重填）
KV_MAX_BYTES = 200_000  # 大的 kv（回測、儀表板、選股表）是算出來的，不備份


def _rows(engine, table) -> list[dict]:
    df = db.read_df(engine, select(table))
    # 不用 to_json：它只留 10 位小數，還原後檢查碼會對不上
    rows = df.astype(object).where(df.notna(), None).to_dict("records")
    return json.loads(json.dumps(rows, ensure_ascii=False, default=lambda x: x.isoformat()))


def export(engine) -> dict:
    db.init_db(engine)  # 剛上新版、網站還沒打開過時，新欄位還沒補，直接讀會失敗
    out = {"exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tables": {}, "kv": {}}
    for name in (*USER_TABLES, *LOG_TABLES):
        out["tables"][name] = _rows(engine, getattr(db, name))
    for r in _rows(engine, db.kv):
        if r["key"] in PRIVATE_KV:
            continue
        if len(json.dumps(r.get("value"), ensure_ascii=False)) <= KV_MAX_BYTES:
            out["kv"][r["key"]] = r.get("value")
    return out


def sequence_sql(name: str) -> str:
    """Postgres：照原本的編號寫回時，自動編號不會跟著往前，要自己接到最大的後面，不然新增會撞號。"""
    return f"SELECT setval(pg_get_serial_sequence('{name}', 'id'), (SELECT max(id) FROM {name}))"


def restore(engine, data: dict) -> dict:
    """持倉、明細、賣出紀錄都是空的才寫回（不會蓋掉現有的）；kv 只補資料庫裡沒有的鍵。
    全新的資料庫會先建表。整份一次寫完：中間出錯就一筆都不留，修好可以再跑一次。"""
    db.init_db(engine)
    done = {}
    with engine.begin() as conn:
        pg = engine.dialect.name == "postgresql"
        if pg:  # 還原到一半時，別的地方不能同時寫這三張表
            conn.exec_driver_sql(f"LOCK TABLE {', '.join(USER_TABLES)} IN SHARE ROW EXCLUSIVE MODE")
        counts = {n: conn.execute(select(func.count()).select_from(getattr(db, n))).scalar() for n in USER_TABLES}
        if any(counts.values()):
            raise RuntimeError(f"資料庫裡已經有資料（{counts}），不還原，免得蓋掉")
        for name in (*USER_TABLES, *LOG_TABLES):
            rows = data["tables"].get(name) or []
            if name in LOG_TABLES and conn.execute(select(func.count()).select_from(getattr(db, name))).scalar():
                rows = []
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
                conn.execute(table.insert(), clean)
                if pg and name in USER_TABLES:
                    conn.exec_driver_sql(sequence_sql(name))
            done[name] = len(rows)
        have = set(conn.execute(select(db.kv.c.key)).scalars())
        added = [{"key": k, "value": v, "updated_at": datetime.now(timezone.utc)} for k, v in data.get("kv", {}).items() if k not in have]
        if added:
            conn.execute(db.kv.insert(), added)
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
