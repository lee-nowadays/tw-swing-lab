"""每日更新第二輪：交易所整晚給空的、某份資料一直抓不到、補舊的那天存不進去。
行情和規則狀態都是假的，不連網。"""

import pandas as pd
import pytest

from test_hc_run import RED, SUB, Site
from twswing.web import daily, db, push, sources
from twswing.web.sources import DayData

NO = "交易所沒有這天的行情，還不確定是不是休市"


class Site2(Site):
    """加上備援：finmind＝那幾天 FinMind 有行情；other(d)＝別的來源說 d 有沒有開市；broken＝存那天會失敗。"""

    def __init__(self, *a):
        self.finmind, self.other, self.asked, self.broken = set(), lambda d: d in self.finmind, [], set()
        super().__init__(*a)
        real = daily.store_day

        def store(eng, data):
            if data.day in self.broken:
                raise ValueError("這天的資料存不進去")
            real(eng, data)
        a[1].setattr(daily, "store_day", store)

    def fetch(self, eng, day, source="auto", prev=None):
        if source != "finmind":
            return super().fetch(eng, day, source, prev)
        if day not in self.finmind:
            return DayData(day, pd.DataFrame(), source="finmind")
        closed, self.closed = self.closed, set()
        data = super().fetch(eng, day, source, prev)
        self.closed, data.source = closed, "finmind"
        return data

    def run(self, when, day=None, **kw):
        def ask(d):
            self.asked.append(d)
            return self.other(d)
        return super().run(when, day, elsewhere=ask, **kw)

    @property
    def closed_days(self):
        return db.get_kv(self.e, "tw_holidays")["days"]

    @property
    def accounts(self):
        """模擬帳戶算到哪天。"""
        return max(d for d, step in self.computed if step)


@pytest.fixture()
def site(tmp_path, monkeypatch):
    s = Site2(db.get_engine(f"sqlite:///{tmp_path / 'w.sqlite'}"), monkeypatch)
    s.run("2026-12-16T19:00:00")
    s.run("2026-12-17T19:00:00")
    push.subscribe(s.e, SUB)
    s.calls.clear()
    return s


# ---------- 有開市的日子不能記成休市 ----------

def test_exchange_outage_over_two_evenings_is_not_a_closed_day(site):
    """週五整晚、週一 18:30 都是空的（包括週一自己），19:30 恢復：週五是真的有開市，要補抓回來。"""
    site.closed = {"2026-12-18", "2026-12-21"}
    site.run("2026-12-18T18:30:00")
    site.run("2026-12-21T18:30:00")
    assert site.closed_days == []
    site.closed = set()
    site.run("2026-12-21T19:30:00")
    assert site.calls[-2:] == [("2026-12-18", "2026-12-17"), ("2026-12-21", "2026-12-18")]
    assert site.closed_days == [] and daily.get_incomplete(site.e) == {}
    assert site.accounts == "2026-12-21" and daily.already_done(site.e, "2026-12-21")


def test_empty_day_that_another_source_has_is_stored_from_there(site):
    """證交所一直說週五沒有、別的來源有：用備援的先存，標成沒收齊；證交所補上後換回完整的。"""
    site.closed, site.finmind = {"2026-12-18"}, {"2026-12-18"}
    site.run("2026-12-18T18:30:00")
    site.run("2026-12-21T18:30:00")
    assert site.closed_days == [] and daily.rows_on(site.e, "2026-12-18")
    assert "FinMind" in daily.get_incomplete(site.e)["2026-12-18"][0]
    assert site.accounts == "2026-12-17"  # 還沒收齊，先不往前算
    site.closed = set()
    site.run("2026-12-22T18:30:00")
    assert daily.get_incomplete(site.e) == {} and site.accounts == "2026-12-22" and site.closed_days == []


def test_empty_day_that_never_comes_back_does_not_hold_the_accounts_for_ever(site):
    site.closed, site.finmind = {"2026-12-18"}, {"2026-12-18"}
    site.run("2026-12-18T18:30:00")
    for d in ("21", "22", "23", "24", "28"):
        site.run(f"2026-12-{d}T18:30:00")
    assert site.accounts == "2026-12-28" and site.closed_days == [] and daily.get_incomplete(site.e) == {}


def test_no_answer_from_others_means_ask_again(site):
    """別的來源也問不到：不下結論，下次再問；問到了才記。"""
    site.closed, site.other = {"2026-12-18"}, lambda d: None
    site.run("2026-12-18T18:30:00")
    site.run("2026-12-21T18:30:00")
    assert site.closed_days == [] and daily.get_incomplete(site.e)["2026-12-18"] == [NO]
    assert "減資、分割還沒比對" in daily.get_incomplete(site.e)["2026-12-21"][0]  # 上一天還沒定下來，這天也要再抓
    site.other = lambda d: False
    site.run("2026-12-21T19:30:00")
    assert site.closed_days == ["2026-12-18"] and daily.get_incomplete(site.e) == {}
    assert site.accounts == "2026-12-21"


def test_empty_day_first_seen_too_late_is_asked_again(site):
    """週五那晚沒跑成，週一才第一次看到週五是空的：週一的存好以後也還要再問，不能就這樣漏掉。"""
    site.closed = {"2026-12-18"}
    site.run("2026-12-21T18:30:00")
    assert site.closed_days == [] and daily.get_incomplete(site.e)["2026-12-18"] == [NO]
    assert "減資、分割還沒比對" in daily.get_incomplete(site.e)["2026-12-21"][0]  # 上一天還沒定下來，這天也要再抓
    site.closed = set()
    site.run("2026-12-21T19:30:00")
    assert daily.rows_on(site.e, "2026-12-18") and daily.already_done(site.e, "2026-12-21")
    assert site.accounts == "2026-12-21"


def test_late_day_rerun_with_an_empty_answer_stays_a_trading_day(site):
    """週五 18:30 還沒公布、19:30 存好了；幾天後手動重跑那天剛好拿到空的，不能變成休市。"""
    site.closed = {"2026-12-18"}
    site.run("2026-12-18T18:30:00")
    site.closed = set()
    site.run("2026-12-18T19:30:00")
    site.run("2026-12-21T18:30:00")
    site.closed = {"2026-12-18"}
    site.run("2026-12-21T20:00:00", day="2026-12-18")
    assert site.closed_days == [] and daily.get_incomplete(site.e) == {}


def test_day_wrongly_on_the_closed_list_comes_off_when_prices_arrive(site):
    db.set_kv(site.e, "tw_holidays", {"days": ["2026-12-18"], "fetched": "2026-12-18"})
    site.run("2026-12-21T18:30:00")
    site.run("2026-12-21T20:00:00", day="2026-12-18")
    assert site.closed_days == [] and site.kv("tw_holidays")["fetched"] == "2026-12-18"


def test_two_closed_days_in_a_row_are_both_remembered(site):
    site.closed = {"2026-12-21", "2026-12-22"}
    site.run("2026-12-18T18:30:00")
    for d in ("21", "22"):
        site.run(f"2026-12-{d}T18:30:00")
    assert site.closed_days == []  # 還沒有後面的行情可以對照
    site.calls.clear()
    site.run("2026-12-23T18:30:00")
    assert site.closed_days == ["2026-12-21", "2026-12-22"]
    assert site.calls[-1] == ("2026-12-23", "2026-12-18")
    assert site.accounts == "2026-12-23"


@pytest.mark.parametrize("finmind, tpex, want", [
    ("2026-12-18", [], True), (None, ["6488"], True), (None, [], False),
    (RuntimeError("額度用完"), [], False), (RuntimeError("額度用完"), RuntimeError("連不上"), None),
    (RuntimeError("額度用完"), ["6488"], True),
])
def test_other_sources_answer(monkeypatch, finmind, tpex, want):
    def give(x):
        if isinstance(x, Exception):
            raise x
        return x

    class Client:
        def fetch(self, dataset, data_id=None, start_date=None, end_date=None):
            assert (dataset, data_id, start_date, end_date) == ("TaiwanStockPrice", "TAIEX", "2026-12-18", "2026-12-18")
            return pd.DataFrame([{"date": give(finmind)}] if give(finmind) else [])
    monkeypatch.setattr(sources, "tpex_quotes", lambda d, http: pd.DataFrame({"stock_id": give(tpex)}))
    assert sources.traded_elsewhere("2026-12-18", Client()) is want


# ---------- 模擬帳戶不會一直停著 ----------

DAYS = ["2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-28", "2026-12-29", "2026-12-30",
        "2026-12-31"]


def test_accounts_follow_when_one_source_is_gone_for_good(site):
    """某一張表從某天起永遠抓不到：放棄重抓的日子照現有資料算下去，帳戶晚幾天但會往前走；規則有變也還說得出來。"""
    site.missing = {d: ["上櫃除權息"] for d in DAYS}
    site.state = {"2026-12-21": ("red", "0050")}
    seen, told = [], []
    for d in DAYS:
        told += site.run(f"{d}T18:30:00")[1]
        site.run(f"{d}T19:30:00")
        seen.append(site.accounts)
    assert seen == ["2026-12-17"] * 5 + ["2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23"]
    assert told == [f"12/21 收盤：\n{RED}"]


def test_dropped_day_is_computed_even_if_today_is_short(site):
    """只有一天補不齊、放棄的那晚今天也沒收齊：前面的帳戶照樣先算，不用再等五天。"""
    site.missing = {d: ["上櫃行情"] for d in ("2026-12-18", "2026-12-28")}
    for d in DAYS[:6]:
        site.run(f"{d}T18:30:00")
    assert site.accounts == "2026-12-24"


def test_old_day_that_cannot_be_saved_does_not_block_today(site):
    site.missing = {"2026-12-18": ["上櫃行情"]}
    site.run("2026-12-18T18:30:00")
    site.missing, site.broken = {}, {"2026-12-18"}
    rc, _ = site.run("2026-12-21T18:30:00")
    assert rc == 1 and daily.last_market_day(site.e) == "2026-12-21"
    assert list(daily.get_incomplete(site.e)) == ["2026-12-18"] and site.accounts == "2026-12-17"
    assert any("12-18 沒存成功" in x for x in site.kv("last_run")["errors"])
    site.broken = set()
    assert site.run("2026-12-22T18:30:00")[0] == 0
    assert site.accounts == "2026-12-22"


def test_today_that_cannot_be_saved_still_fails_loudly(site):
    site.broken = {"2026-12-18"}
    with pytest.raises(ValueError):
        site.run("2026-12-18T18:30:00")


# ---------- 休市日把前一天補好 ----------

def test_repair_on_a_closed_day_counts_as_finished(site):
    site.run("2026-12-23T18:30:00")
    site.down = {"2026-12-24"}
    assert site.run("2026-12-24T18:30:00")[0] == 1
    site.down = set()
    assert site.run("2026-12-25T18:30:00")[0] == 0
    assert site.kv("last_run")["date"] == "2026-12-24" and site.kv("last_run")["complete"] is True
    assert site.kv("freshness")["last_run"]["complete"] is True


def test_open_day_without_data_yet_is_not_finished(site):
    """補好前一天、今天還沒公布：不能說今天跑完了。"""
    site.down = {"2026-12-18"}
    site.run("2026-12-18T18:30:00")
    site.down, site.closed = set(), {"2026-12-21"}
    site.run("2026-12-21T18:30:00")
    assert site.kv("last_run")["date"] == "2026-12-18" and site.kv("last_run")["complete"] is False
