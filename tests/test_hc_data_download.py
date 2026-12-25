"""整套下載（download.main）：不連網，用假的 FinMind 跑真的流程。沒抓完的接著抓、補晚公布的那天、抓完才標記。"""

import sqlite3

import pytest

from twswing.data import download as D
from twswing.data.finmind import FinMindClient

DAYS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21"]


class Response:
    status_code, text = 200, ""

    def __init__(self, rows):
        self.rows = rows

    def json(self):
        return {"data": self.rows}


class FakeFinMind:
    """late：{代號: 目前公布到哪天}，其他都公布到 today。budget：發幾次請求以後被中斷（像 GitHub 時間到）。"""

    def __init__(self, today, late=None, budget=None):
        self.today, self.late, self.budget, self.asked = today, late or {}, budget, []

    def get(self, url, params, headers, timeout):
        if self.budget is not None and len(self.asked) >= self.budget:
            raise KeyboardInterrupt
        ds, sid = params["dataset"], params.get("data_id")
        self.asked.append((ds, sid, params.get("start_date")))
        days = [d for d in DAYS if (params.get("start_date") or "") <= d
                <= min(params.get("end_date") or self.today, self.late.get(sid, self.today))]
        if ds == "TaiwanStockInfo":
            return Response([{"stock_id": s, "stock_name": s, "type": "twse", "industry_category": "x"}
                             for s in ("1111", "2330")])
        if ds == "TaiwanStockDelisting":
            return Response([{"date": "2010-01-01", "stock_id": "9999", "stock_name": "x"}])
        if ds == "TaiwanStockTradingDate":
            return Response([{"date": d} for d in days])
        if ds == "TaiwanStockPrice":
            return Response([{"stock_id": sid, "date": d, "open": 1.0, "max": 1.0, "min": 1.0, "close": 1.0,
                              "Trading_Volume": 1, "Trading_money": 1} for d in days])
        if ds == "TaiwanStockInstitutionalInvestorsBuySell":
            return Response([{"stock_id": sid, "date": d, "name": "Investment_Trust", "buy": 2, "sell": 1} for d in days])
        if ds == "USStockPrice":
            return Response([{"stock_id": sid, "date": d, "Open": 1, "High": 1, "Low": 1, "Close": 1, "Adj_Close": 1}
                             for d in days])
        return Response([])


@pytest.fixture()
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "candidate_ids", lambda store, ids, *a: list(ids))  # 只有幾天資料，算不出成交值前 200 名
    path = tmp_path / "t.sqlite"

    def go(source, *more):
        monkeypatch.setattr(D, "FinMindClient", lambda token: FinMindClient(token, session=source, sleep=lambda s: None))
        try:
            D.main(["--db", str(path), "--start", DAYS[0], "--end", source.today, *more])
        except KeyboardInterrupt:
            return False
        return True

    go.path = path
    go.days = lambda sid: [d for (d,) in sqlite3.connect(path).execute(
        "SELECT date FROM prices WHERE stock_id = ? ORDER BY date", (sid,))]
    go.behind = lambda through: sqlite3.connect(path).execute(
        "SELECT COUNT(*) FROM fetch_log WHERE dataset = 'TaiwanStockInstitutionalInvestorsBuySell' "
        "AND fetched_through < ?", (through,)).fetchone()[0]
    go.complete = lambda: D.main(["--db", str(path), "--check"]) == 0
    return go


def test_day_published_late_is_filled_by_the_next_run(run):
    """加權指數先公布、個股晚一點：那一天下次要補回來，不會永遠缺一天。"""
    assert run(FakeFinMind("2026-12-17", late={"2330": "2026-12-16", "0050": "2026-12-16"}))
    assert run.days("TAIEX")[-1] == "2026-12-17" and run.days("2330")[-1] == "2026-12-16"
    assert run(FakeFinMind("2026-12-18"))
    assert run.days("2330") == run.days("0050") == run.days("TAIEX") == DAYS[:5]


def test_overlap_costs_no_extra_requests(run):
    """往前多抓 30 天只是把日期拉長：請求數一樣，同一天再跑一次也不會重抓。"""
    first, again, later = FakeFinMind("2026-12-17"), FakeFinMind("2026-12-17"), FakeFinMind("2026-12-18")
    assert run(first) and run(again) and run(later)
    def prices(src):
        return [sid for ds, sid, _ in src.asked if ds == "TaiwanStockPrice"]
    assert prices(again) == ["TAIEX"]  # 只有查公布進度那一次
    assert sorted(prices(later)) == sorted(prices(first))
    # 2026-12-04 是查公布進度（往前 14 天）；其他都往前重疊，不會早於 --start
    assert {start for ds, _, start in later.asked if ds == "TaiwanStockPrice"} == {"2026-12-04", DAYS[0]}


def test_second_run_for_the_same_day_finishes(run):
    """一次抓不完：同一個目標日再跑一次要接著抓完，不從頭來（週末兩次排程靠這個）。"""
    assert run(FakeFinMind("2026-12-17"))
    whole = FakeFinMind("2026-12-18")
    cut = FakeFinMind("2026-12-18", budget=13)
    assert not run(cut) and run.behind("2026-12-18") > 0
    assert run(whole) and run.behind("2026-12-18") == 0
    assert len(whole.asked) < 20  # 股價那一段不重抓


def test_leveraged_etf_is_downloaded_with_the_benchmarks(run):
    assert run(FakeFinMind("2026-12-18"))
    assert run.days("00631L") == run.days("0050") == DAYS[:5]
