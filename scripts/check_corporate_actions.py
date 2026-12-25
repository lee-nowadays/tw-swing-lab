"""檢查資料庫裡的除權息、減資、分割紀錄，只讀不改。要改哪幾筆由人看過再決定。

    DATABASE_URL=... PYTHONPATH=src python scripts/check_corporate_actions.py
    （--since 2026-12-23 可以改從哪天開始看第 2 項）

1. 同一檔同一天有兩筆以上：還原股價和模擬帳戶會重複算。
2. 12/23 起用參考價推出來的（reference），參考價剛好等於當天收盤的：多半是「不比價」被當成平盤記進來的。
   當天真的平盤也會列出來，所以是「可疑」，不是一定錯。
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd
from sqlalchemy import and_, select

from twswing.web import db
from twswing.web.sources import JUMP_LIMIT

SINCE = "2026-12-23"  # 這天起前一天沒成交的股票也拿來和參考價比


def read_only(engine, stmt) -> pd.DataFrame:
    """連線設成唯讀再查：程式寫錯也改不到資料。"""
    pg = engine.dialect.name == "postgresql"
    with engine.connect() as conn:
        if pg:
            conn = conn.execution_options(postgresql_readonly=True)
        else:
            conn.exec_driver_sql("PRAGMA query_only = ON")
        try:
            return pd.read_sql(stmt, conn)
        finally:
            if not pg:
                conn.exec_driver_sql("PRAGMA query_only = OFF")


def duplicates(engine) -> pd.DataFrame:
    ca = db.corporate_actions
    df = read_only(engine, select(ca))
    return df[df.duplicated(["stock_id", "date"], keep=False)].sort_values(["date", "stock_id", "kind"])


def suspicious(engine, since: str = SINCE) -> pd.DataFrame:
    """參考價等於當天收盤的 reference。big＝和前一筆收盤差超過漲跌幅限制，可能真的是減資、分割。"""
    ca, p = db.corporate_actions, db.prices
    df = read_only(engine, select(ca, p.c.close).join(p, and_(p.c.stock_id == ca.c.stock_id, p.c.date == ca.c.date))
                   .where(ca.c.kind == "reference", ca.c.date >= since))
    df = df[(df["after_price"] - df["close"]).abs() < 0.005].sort_values(["date", "stock_id"])
    return df.assign(big=(df["after_price"] / df["before_price"] - 1).abs() > JUMP_LIMIT)


def report(engine, since: str = SINCE) -> str:
    dup, sus = duplicates(engine), suspicious(engine, since)
    pairs = dup.groupby(["date", "stock_id"], sort=True)
    out = [f"1. 同一檔同一天有兩筆以上：{len(pairs)} 組"]
    out += [f"   {d} {sid}：" + "、".join(f"{r.kind} {r.before_price:g}→{r.after_price:g}" for r in g.itertuples())
            for (d, sid), g in pairs]
    out.append(f"2. {since} 起，參考價等於當天收盤的 reference：{len(sus)} 筆")
    out += [f"   {r.date} {r.stock_id}：{r.before_price:g}→{r.after_price:g}（{(r.after_price / r.before_price - 1) * 100:+.1f}%）"
            + ("超過漲跌幅限制，可能真的是減資、分割，先查交易所公告的參考價" if r.big else "可能只是停牌或沒成交後的一般漲跌")
            for r in sus.itertuples()]
    if len(dup) or len(sus):
        out.append("這支程式沒有改任何資料。重跑那天的每日更新（指定日期），資料抓齊時會照現在的規則重存；"
                   "已經往前跑過的模擬帳戶不會跟著改。")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="檢查除權息紀錄（只讀）")
    ap.add_argument("--since", default=SINCE)
    args = ap.parse_args(argv)
    print(report(db.get_engine(), args.since))
    return 0


if __name__ == "__main__":
    sys.exit(main())
