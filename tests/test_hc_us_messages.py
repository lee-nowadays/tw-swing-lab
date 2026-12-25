"""美股更新出錯時印的那一句：短、看得懂，持股統一寫「你的持股」。代號都是假的。"""

import re
import time

import pytest
from sqlalchemy.exc import OperationalError

from twswing.data import finmind
from twswing.web import db, us_daily
from test_hc_data_us import EXTRA, bars, now

DAY = "2026-12-17"
ROW = f"cannot store {EXTRA}\nDETAIL:  Failing row contains ({EXTRA}, 1)."


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'web.sqlite'}"
    monkeypatch.setenv("DATABASE_URL", url)
    e = db.get_engine(url)
    db.init_db(e)
    db.upsert(e, db.us_symbols, [{"stock_id": EXTRA, "name": None}])
    with e.begin() as c:
        c.execute(db.holdings.insert().values(stock_id=EXTRA, shares=1))
    assert EXTRA in us_daily.tickers_to_track(e)
    return e


def seen(capsys):
    out = capsys.readouterr()
    return out.out + out.err


def good(tickers, start):
    return bars([t for t in tickers if t != EXTRA], start, DAY)


def broken(tickers, start):
    raise RuntimeError(f"no data for {EXTRA}")


def test_first_source_fails_and_the_second_works(engine, capsys):
    assert us_daily.run(engine, (("甲", broken), ("乙", good)), now(DAY)) == 0
    text = seen(capsys)
    assert "甲 失敗：no data for （你的持股）" in text and EXTRA not in text
    assert EXTRA not in str(db.get_kv(engine, "us_last_run"))


class Busy:
    """FinMind 一直回 402。"""
    status_code, text = 402, "busy"

    def get(self, *a, **k):
        return self


def test_waiting_message_of_the_backup_source(engine, capsys, monkeypatch):
    monkeypatch.setattr(finmind.requests, "Session", Busy)
    init = finmind.FinMindClient.__init__
    monkeypatch.setattr(init, "__defaults__", tuple((lambda s: None) if d is time.sleep else d for d in init.__defaults__))
    with pytest.raises(finmind.FinMindError):
        us_daily.fetch_finmind([EXTRA], "2026-12-01")
    text = seen(capsys)
    assert "USStockPrice/（你的持股）: 402" in text and EXTRA not in text


def test_download_messages_stay_the_same(capsys):
    client = finmind.FinMindClient(None, session=Busy(), sleep=lambda s: None, backoff_402=(1,))
    with pytest.raises(finmind.FinMindError):
        client.fetch("USStockPrice", "QQQ")
    assert "USStockPrice/QQQ: 402 超過請求上限，1 秒後重試" in seen(capsys)


def test_database_errors_stay_short(engine):
    with pytest.raises(OperationalError) as e, engine.begin() as c:
        c.exec_driver_sql("INSERT INTO no_such_table VALUES (?)", (EXTRA,))
    assert EXTRA not in str(e.value)


def test_a_crash_prints_where_and_what(engine, capsys, monkeypatch):
    def boom(*a, **k):
        raise ValueError(ROW)
    monkeypatch.setattr(us_daily, "run", boom)
    assert us_daily.main([]) == 1
    text = seen(capsys)
    assert "ValueError：cannot store （你的持股）" in text and "in boom" in text
    assert EXTRA not in text and "Failing row" not in text
    assert db.get_kv(engine, "us_last_error")["at"]  # 網站照樣會說上次失敗


def test_a_crash_before_the_holdings_can_be_read_prints_the_kind(engine, capsys, monkeypatch):
    def boom(*a, **k):
        raise ValueError(f"cannot store {EXTRA}")
    monkeypatch.setattr(us_daily, "run", boom)
    monkeypatch.setattr(us_daily, "tickers_to_track", boom)  # 讀不到持股清單
    assert us_daily.main([]) == 1
    text = seen(capsys)
    assert re.search(r"^ValueError", text, re.M) and EXTRA not in text


def test_an_unreachable_database_still_says_why(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'no' / 'web.sqlite'}")
    assert us_daily.main([]) == 1
    assert "OperationalError：" in seen(capsys)


@pytest.mark.parametrize("ticker, text, want", [
    ("F", "FinMind 失敗：USStockPrice/F: Failed", "FinMind 失敗：USStockPrice/（你的持股）: Failed"),
    ("T", "Read Timeout for data_id=T&start_date=2026-12-01T00:00", "Read Timeout for data_id=（你的持股）&start_date=2026-12-01T00:00"),
    ("C", "Connection refused", "Connection refused"),
    ("ON", "SECOND: ON 沒有資料", "SECOND: （你的持股） 沒有資料"),
    ("BRK.B", "/BRK.B: HTTP 500", "/（你的持股）: HTTP 500"),
])
def test_short_symbols_leave_ordinary_words_alone(ticker, text, want):
    assert us_daily.mask_private([text], ["QQQ", ticker]) == [want]


def test_a_database_error_leaves_out_the_sql(engine, capsys, monkeypatch):
    def boom(*a, **k):
        with engine.begin() as c:
            c.exec_driver_sql("INSERT INTO no_such_table VALUES (?)", (EXTRA,))
    monkeypatch.setattr(us_daily, "run", boom)
    assert us_daily.main([]) == 1
    text = seen(capsys)
    last = text.strip().splitlines()[-1]
    assert last.startswith("OperationalError：") and "no such table" in last
    assert "[SQL" not in text and "sqlalche.me" not in text
