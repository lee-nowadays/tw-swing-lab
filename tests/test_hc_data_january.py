"""1 月重跑回測：ETF 的行情要跟加權一樣新，不能拿停在 12 月的價格算。行情都是假的。"""

import pandas as pd
import pytest

from twswing.data.store import Store
from twswing.research import allocations as A
from twswing.research import backtest as B

CSV_DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-11-02", "2026-12-16")]
NEW_DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-12-17", "2027-01-15")]


def bars(sid, days, close):
    return pd.DataFrame({"stock_id": sid, "date": days, "open": close, "high": close, "low": close, "close": close,
                         "volume": 1000, "turnover": 1000})


@pytest.fixture()
def db(tmp_path, monkeypatch):
    csv = tmp_path / "market"
    csv.mkdir()
    pd.concat([bars(s, CSV_DAYS, c) for s, c in (("TAIEX", 100.0), ("0050", 50.0), ("00631L", 20.0))]).to_csv(
        csv / "prices.csv", index=False)
    pd.DataFrame([{"stock_id": "0050", "date": "2026-11-20", "kind": "dividend", "before_price": 50.0,
                   "after_price": 49.0}]).to_csv(csv / "corporate_actions.csv", index=False)
    monkeypatch.setattr(B, "MARKET_DIR", csv)

    def make(ids, days=NEW_DAYS):
        path = tmp_path / f"{len(ids)}-{len(days)}.sqlite"
        s = Store(path)
        s.upsert("stocks", pd.DataFrame([{"stock_id": "0050", "name": "x", "market": "twse", "industry": "ETF",
                                          "delisted_on": None}]))
        for sid in ids:
            s.upsert("prices", bars(sid, CSV_DAYS[5:] + days, 101.0 if sid == "TAIEX" else 60.0))
        s.upsert("corporate_actions", pd.DataFrame([{"stock_id": "0050", "date": "2027-01-08", "kind": "dividend",
                                                     "before_price": 60.0, "after_price": 57.0}]))
        s.close()
        return str(path)
    return make


def test_backtest_stops_when_an_etf_is_old(db, tmp_path, capsys):
    out, cfg = tmp_path / "bt.json", tmp_path / "cfg.json"
    with pytest.raises(SystemExit) as err:
        B.main(["--db", db(["TAIEX", "0050"]), "--out", str(out), "--config", str(cfg)])
    text = capsys.readouterr().out
    assert err.value.code == 1 and "00631L 只到 2026-12-16" in text and "2027-01-15" in text
    assert not out.exists() and not cfg.exists()


def test_backtest_accepts_full_or_slightly_late_etfs(db):
    B.check_etf_days(B.load_sqlite(db(["TAIEX", "0050", "00631L"])))
    B.check_etf_days(B.load_sqlite(db(["TAIEX", "0050"], NEW_DAYS[:1])))  # 現在的完整資料庫：加權多一天，照跑


def test_allocations_use_new_days_from_the_database(db, monkeypatch):
    panel = A.load_market_with(db(["TAIEX", "0050", "00631L"]))
    assert list(panel.dates) == CSV_DAYS + NEW_DAYS  # CSV 比資料庫早開始的那段照樣留著
    assert {panel.raw_close[s].last_valid_index() for s in ("0050", "00631L")} == {"2027-01-15"}
    assert panel.raw_close["0050"].loc[CSV_DAYS[-1]] == 50.0 and panel.raw_close["0050"].iloc[-1] == 60.0
    assert panel.close["0050"].loc["2027-01-07"] == pytest.approx(57.0)  # 1 月的除息有還原
    with pytest.raises(SystemExit):
        A.load_market_with(db(["TAIEX", "0050"]))


def test_allocations_without_db_read_only_the_csv(db, monkeypatch):
    seen = []

    class Stop(Exception):
        pass

    def stop(panel, *a):
        seen.append(panel)
        raise Stop
    monkeypatch.setattr(A, "plan_curve", stop)
    path = db(["TAIEX", "0050", "00631L"])
    for argv in ([], ["--db", path]):
        with pytest.raises(Stop):
            A.main(argv)
    pd.testing.assert_frame_equal(seen[0].close, B.load_market_only().close)
    assert seen[1].dates[-1] == "2027-01-15"
