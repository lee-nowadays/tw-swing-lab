"""test_hc_holdings_*.py 共用：每個測試一個全新的資料庫。

平常用 SQLite；設了環境變數 TEST_PG_URL（自己開的測試用 Postgres）就改用它，每次開一個新的 schema，用完只刪那一個。
"""
import os
import uuid
from contextlib import contextmanager

from sqlalchemy import create_engine

from twswing.web import db

PG = os.environ.get("TEST_PG_URL")


@contextmanager
def fresh_url(tmp_path, name="t"):
    """全新、還沒建表的資料庫的連線字串。"""
    if not PG:
        yield f"sqlite:///{tmp_path / (name + '.sqlite')}"
        return
    schema = f"hc_{uuid.uuid4().hex[:12]}"
    admin = db.get_engine(PG)
    with admin.begin() as c:
        c.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    try:
        yield PG + ("&" if "?" in PG else "?") + f"options=-csearch_path%3D{schema}"
    finally:
        with admin.begin() as c:
            c.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        admin.dispose()


def raw_engine(url):
    return create_engine(url.replace("postgresql://", "postgresql+psycopg://"))
