"""美股更新：該有的那個交易日 QQQ 沒進資料庫，那次執行要變紅；休市、重跑、只少一檔持股都不變。資料都是假的。"""

import pytest
from sqlalchemy import select

from test_hc_data_us import EXTRA, closes, engine, now, source  # noqa: F401
from test_keep_awake import at, simulate
from twswing.web import api, db, us_daily


def down(tickers, start):
    raise RuntimeError(f"no data for {tickers}")


def health(engine):  # noqa: F811
    return api.run_health(db.get_kv(engine, "us_last_run"), db.get_kv(engine, "us_last_error", None))


def test_missing_night_is_red_and_keeps_what_was_fetched(engine, capsys):  # noqa: F811
    assert us_daily.run(engine, (("a", source("2026-12-14")),), now("2026-12-14")) == 0
    late = (("a", source("2026-12-15")), ("b", source("2026-12-15")))
    assert us_daily.run(engine, late, now("2026-12-16")) == 1
    assert closes(engine, "QQQ").index[-1] == closes(engine, EXTRA).index[-1] == "2026-12-15"  # 抓到的照存、照算
    assert db.read_df(engine, select(db.us_daily.c.date))["date"].max() == "2026-12-15"
    assert "2026-12-16" in capsys.readouterr().out
    # 網站：更新有跑完，不寫「上次更新失敗」；資料晚一天由日期去說
    assert health(engine)["failed_at"] is None
    assert db.get_kv(engine, "us_last_run")["date"] == "2026-12-15"
    # 隔天補齊就變回綠的
    assert us_daily.run(engine, (("a", source("2026-12-17")),), now("2026-12-17")) == 0


def test_second_source_with_the_night_is_green(engine):  # noqa: F811
    assert us_daily.run(engine, (("a", source("2026-12-15")), ("b", source("2026-12-16"))), now("2026-12-16")) == 0


@pytest.mark.parametrize("fetchers", [(("a", down), ("b", down)), (("a", source("2026-12-15")),)])
def test_rerun_with_complete_data_stays_green(engine, fetchers):  # noqa: F811
    """資料已經齊了，重跑時來源剛好連不上或給舊的：不用變紅。"""
    assert us_daily.run(engine, (("a", source("2026-12-16")),), now("2026-12-16")) == 0
    assert us_daily.run(engine, fetchers, now("2026-12-16")) == 0


def test_us_holiday_is_green(engine):  # noqa: F811
    assert us_daily.run(engine, (("a", source("2026-12-24")),), now("2026-12-24")) == 0
    assert us_daily.run(engine, (("a", source("2026-12-24")),), now("2026-12-25")) == 0  # 聖誕節
    assert us_daily.run(engine, (("a", down),), now("2026-12-25")) == 0


def test_only_a_holding_or_spy_missing_is_green_and_not_named(engine, capsys):  # noqa: F811
    assert us_daily.run(engine, (("a", source("2026-12-16", skip=(EXTRA, "SPY"))), ("b", down)), now("2026-12-16")) == 0
    out = capsys.readouterr().out
    assert "持股有 1 檔" in out and EXTRA not in out


def test_red_run_never_prints_a_holding(engine, capsys):  # noqa: F811
    assert us_daily.run(engine, (("a", down), ("b", source("2026-12-15", skip=(EXTRA,)))), now("2026-12-16")) == 1
    assert us_daily.run(engine, (("a", down), ("b", down)), now("2026-12-16")) == 1
    out = capsys.readouterr()
    assert EXTRA not in out.out + out.err


def test_alarm_does_not_press_again_after_a_red_run():
    """晚上的鬧鐘只看有沒有跑過：紅的也算跑過，不會整天一直重按。"""
    red = [("us-daily.yml", at("2026-12-26T06:35:00"), "schedule", "failure")]
    gh, _, _ = simulate("2026-12-26T08:00:00", red)
    assert [p for p in gh.pressed if p[1] == "us-daily.yml"] == []


def test_rerun_is_red_when_prices_are_stored_but_the_signal_never_was(engine, monkeypatch):  # noqa: F811
    assert us_daily.run(engine, (("a", source("2026-12-16")),), now("2026-12-16")) == 0

    def broken(_):
        raise RuntimeError("算到一半斷線")
    with monkeypatch.context() as m:
        m.setattr(us_daily, "compute_and_store", broken)
        with pytest.raises(RuntimeError):
            us_daily.run(engine, (("a", source("2026-12-17")),), now("2026-12-17"))
    assert us_daily.run(engine, (("a", down),), now("2026-12-17")) == 1
