"""美股模擬帳戶的大盤配法：抓價格、設定、網站和連接器讀到的。假資料，不連網路。"""

import pandas as pd
import pytest

from twswing.data.us import nyse_open
from twswing.web import api, db, look, us_paper

DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2025-01-02", "2026-12-21") if nyse_open(d.strftime("%Y-%m-%d"))]
PRICE = {"VT": 100, "SPY": 500, "QQQ": 400, "VIG": 200}


def frame(days=DAYS, scale=None):
    out = []
    for t, p in PRICE.items():
        c = [p * (1 + 0.0005 * DAYS.index(d)) * (scale or {}).get(t, 1) for d in days]
        out.append(pd.DataFrame({"stock_id": t, "date": days, "open": c, "close": c, "div": [0.5 if d.endswith("-15") else 0.0 for d in days]}))
    return pd.concat(out, ignore_index=True)


@pytest.fixture
def site(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path}/x.sqlite")
    db.init_db(e)
    q = frame().query("stock_id == 'QQQ'")
    recent = q[q["date"] >= "2026-06-01"]
    db.upsert(e, db.us_prices, [{"stock_id": "QQQ", "date": r.date, "open": r.open, "high": r.open, "low": r.open, "close": r.close,
                                 "adj_close": r.close, "volume": 1} for r in recent.itertuples()])
    db.upsert(e, db.us_daily, [{"date": r.date, "on": 1, "exposure": 1.0, "detail": {"dist": 0.05}} for r in recent.itertuples()])
    us_paper.step(e)
    return e


def no_backup(since):
    raise OSError("沒有網路")


def fill(e, df=None, backup=no_backup):
    return us_paper.step_mix(e, lambda: frame() if df is None else df, backup, DAYS[-1])


def by(v):
    return {a["id"]: a for a in v["accounts"]}


def test_accounts_start_from_january_when_nobody_picked_a_day(site):
    before = by(us_paper.view(site))
    assert set(before) == {"qqq", "rule"} and before["qqq"]["started_on"] == DAYS[-1]  # 價格還沒抓到：照舊
    fill(site)
    v = us_paper.view(site)
    a = by(v)
    assert list(a) == ["vt", "spy", "qqq", "vig", "vt_qqq", "spy_qqq", "spy_qqq_half", "vig_qqq", "rule"] and v["config"]["start_on"] == "2025-12-31"
    assert db.get_kv(site, "us_paper")["start_on"] == DAYS[-1]  # 存著的設定沒被改掉，退回舊版就跟原來一樣
    assert a["spy"]["vs"] == 0 and {p["sid"] for p in a["vig_qqq"]["positions"]} == {"VIG", "QQQ"}
    assert all(len(x["curve"]) == len(v["dates"]) for x in v["accounts"] if "curve" in x) and v["dates"][-1] == DAYS[-1]
    assert a["rule"]["started_on"] == "2025-12-31"  # 網站存的只從 6 月開始，前面用長的那份補


def test_spans_start_at_a_year_end_and_change_in_april():
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2008-07-01", "2027-06-30") if nyse_open(d.strftime("%Y-%m-%d"))]
    at = lambda last: [(s["name"], s["start_on"]) for s in us_paper.spans([d for d in days if d <= last])]  # noqa: E731
    now = [("2008 年起", "2008-07-01"), ("2022 年起", "2021-12-31"), ("2026 年起", "2025-12-31")]
    assert at("2026-12-31") == at("2027-01-04") == at("2027-03-31") == now  # 隔天、剛換年都不會跑掉
    assert at("2027-04-01") == [now[0], ("2023 年起", "2022-12-30"), ("2027 年起", "2026-12-31")]  # 12/31 是週六就用前一個交易日
    assert us_paper.spans(["2026-06-01", "2026-06-02"]) == [{"id": "all", "name": "2026 年起", "start_on": "2026-06-01"}]


def test_looking_at_a_span_changes_nothing_that_is_saved(site):
    fill(site)
    us_paper.set_config(site, 50_000, "2026-03-02")
    saved = db.get_kv(site, "us_paper")
    v = us_paper.view(site, "all")
    assert {(a["started_on"], a["capital"]) for a in v["accounts"]} == {(v["config"]["earliest_start"], 50_000)} and db.get_kv(site, "us_paper") == saved
    for span in (None, "set", "亂寫"):
        assert us_paper.view(site, span)["config"]["start_on"] == "2026-03-02"


def test_changing_only_the_money_keeps_the_saved_day(site):
    fill(site)
    before = db.get_kv(site, "us_paper")
    us_paper.set_config(site, 50_000, "same")
    assert db.get_kv(site, "us_paper") == {**before, "capital": 50_000}  # 沒選過日子的還是沒選過
    assert [s["id"] for s in us_paper.view(site)["spans"]] == ["all", "year"]
    us_paper.set_config(site, 50_000, "2026-03-02")
    us_paper.set_config(site, 20_000, "same")
    v = us_paper.view(site, "all")
    assert v["spans"][-1] == {"id": "set", "name": "2026/3/2 起", "start_on": "2026-03-02"}
    assert db.get_kv(site, "us_paper")["start_on"] == "2026-03-02" and v["config"]["capital"] == 20_000
    us_paper.set_config(site, 20_000, "2026-01-02")  # 以前「今年」那顆存的，和「2026 年起」幾乎一樣
    assert "set" not in [s["id"] for s in us_paper.view(site)["spans"]]


def test_annual_return_only_after_two_years(site):
    fill(site)
    assert all(a["annual"] is None for a in us_paper.view(site, "all")["accounts"])
    with pytest.MonkeyPatch.context() as m:
        m.setattr(us_paper, "LONG", 1)
        a = by(us_paper.view(site, "all"))["spy"]
    years = (pd.Timestamp(a["date"]) - pd.Timestamp(a["started_on"])).days / 365.25
    assert (1 + a["annual"]) ** years == pytest.approx(1 + a["return"])


def test_picked_day_and_capital_apply_to_every_account(site):
    fill(site)
    us_paper.set_config(site, 50_000, "2026-03-02")
    assert {(a["started_on"], a["capital"]) for a in us_paper.view(site)["accounts"]} == {("2026-03-02", 50_000)}
    assert db.read_df(site, db.holdings.select()).empty


def test_rule_account_is_unchanged_by_the_new_accounts(site):
    us_paper.set_config(site, 30_000, "2026-06-01")
    was = by(us_paper.view(site))["rule"]
    fill(site)
    now = by(us_paper.view(site))["rule"]
    assert now["equity"] == was["equity"] and now["trades"] == was["trades"] and now["mdd"] == was["mdd"]


def test_bad_download_never_replaces_good_prices(site):
    fill(site)
    good = db.get_kv(site, "us_mix_bars")
    half = frame()
    half.loc[(half["stock_id"] == "SPY") & (half["date"] < "2026-01-01"), ["open", "close"]] /= 2
    blank = frame()
    blank.loc[blank["stock_id"] == "VT", "open"] = float("nan")
    for bad in (frame(DAYS[300:]), frame()[lambda d: d["stock_id"] != "VT"], frame()[["stock_id", "date"]], half, blank,
                frame().assign(div=0.0), frame([d for d in DAYS if d != "2026-05-12"])):
        assert "Yahoo" in fill(site, bad)
        assert db.get_kv(site, "us_mix_bars") == good
    fill(site, frame(scale={"QQQ": 0.5}))  # 整段一起換比例＝分割，要換
    assert db.get_kv(site, "us_mix_bars")["px"]["QQQ"]["c"][0] == pytest.approx(good["px"]["QQQ"]["c"][0] / 2, abs=1e-3)


def test_a_dividend_yahoo_lost_is_filled_in_once():
    b = us_paper.to_book(frame().assign(div=0.0), DAYS[-1])
    assert b["divs"]["VT"] == {"2026-12-18": 1.1642}
    x = frame().assign(div=0.0)
    x.loc[(x["stock_id"] == "VT") & (x["date"] == "2026-12-17"), "div"] = 1.2
    assert us_paper.to_book(x, DAYS[-1])["divs"]["VT"] == {"2026-12-17": 1.2}


def test_a_missing_dividend_is_mentioned_in_the_log(site):
    x = frame()
    x.loc[(x["stock_id"] == "SPY") & (x["date"] > "2026-06-01") & (x["date"] < "2026-10-01"), "div"] = 0.0
    assert "SPY 2026-08" in us_paper.step_mix(site, lambda: x, no_backup, DAYS[-1])


def test_backup_only_adds_days_on_the_same_scale(site):
    us_paper.step_mix(site, lambda: frame(DAYS[:-3]), no_backup, DAYS[-4])
    def down():
        raise OSError("壞了")
    us_paper.step_mix(site, down, lambda since: frame([d for d in DAYS if d >= since], {"SPY": 0.5}), DAYS[-1])
    assert db.get_kv(site, "us_mix_bars")["days"][-1] == DAYS[-4]  # 對不起來：不接
    us_paper.step_mix(site, down, lambda since: frame([d for d in DAYS if d >= since]), DAYS[-1])
    b = db.get_kv(site, "us_mix_bars")
    assert b["days"][-1] == DAYS[-1] and all(len(x) == len(b["days"]) for p in b["px"].values() for x in p.values())
    assert by(us_paper.view(site))["vt"]["date"] == DAYS[-1]


def test_days_line_up_when_one_side_misses_a_day(site):
    fill(site, frame([d for d in DAYS if d != "2026-08-12"]))
    v = us_paper.view(site)
    assert all(len(a["curve"]) == len(v["dates"]) for a in v["accounts"] if "curve" in a)
    fill(site)
    assert len(us_paper.view(site)["dates"]) == len(v["dates"]) + 1


def test_connector_lists_every_account(site, monkeypatch):
    fill(site)
    monkeypatch.setattr(api, "engine", lambda: site)
    monkeypatch.setattr(api, "read_paper", lambda: {"config": {"main": "x"}, "data_date": None, "accounts": [], "detail": {}})
    us = look.paper()["us"]
    assert [a["name"] for a in us["accounts"]] == ["全球股市 VT", "美股大盤 SPY", "那斯達克 100 QQQ", "股息成長 VIG", "VT 70%＋QQQ 30%",
                                                 "SPY 70%＋QQQ 30%", "SPY 50%＋QQQ 50%", "VIG 70%＋QQQ 30%", "QQQ 200 日線策略"]
    assert us["accounts"][4]["holding"].keys() == {"VT", "QQQ"} and us["accounts"][1]["vs_spy_points"] == 0


def old_book(e):
    """換標的以前存的：有 SHY，沒有 VIG。"""
    fill(e, frame(DAYS[:-2]))
    b = db.get_kv(e, "us_mix_bars")
    n = len(b["days"])
    b["px"] = {t: b["px"][t] for t in ("VT", "SPY", "QQQ")} | {"SHY": {"o": [80.0] * n, "c": [80.0] * n}}
    b["divs"] = {t: b["divs"][t] for t in ("VT", "SPY", "QQQ")} | {"SHY": {}}
    db.set_kv(e, "us_mix_bars", b)


def test_new_tickers_appear_after_the_next_download(site):
    old_book(site)
    assert [a["id"] for a in us_paper.view(site)["accounts"]] == ["vt", "spy", "qqq", "vt_qqq", "spy_qqq", "spy_qqq_half", "rule"]  # 還沒重抓：先少幾種，不會壞
    fill(site)
    assert len(us_paper.view(site)["accounts"]) == 9 and set(db.get_kv(site, "us_mix_bars")["px"]) == set(us_paper.SIDS)


def test_backup_works_on_prices_saved_before_the_tickers_changed(site):
    old_book(site)
    def down():
        raise OSError("壞了")
    us_paper.step_mix(site, down, lambda since: frame([d for d in DAYS if d >= since]), DAYS[-1])
    b = db.get_kv(site, "us_mix_bars")
    assert b["days"][-1] == DAYS[-1] and set(b["px"]) == {"VT", "SPY", "QQQ"}
    assert by(us_paper.view(site))["vt"]["date"] == DAYS[-1]
