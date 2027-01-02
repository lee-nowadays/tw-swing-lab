"""網站「前瞻檢查」頁（第七輪審查 M3、第 10 項）和各頁模擬實驗期限，全部是純函式。

- 期限從 config/forward_windows.json 讀（T-decisions-v3 B1：新高突破、核心加衛星 12 個月到 2027-12-17；QLD 照原登記）。
  status.py 是登記過的檔（EXPERIMENT_MONTHS 還是 6），不改它；網站一律以設定檔為準，status.experiment 只在設定檔壞掉時當備援。
- 有檢查結果（web/forward_io.py 每天寫進資料庫 kv「forward_status」）就照它；還沒有時用登記日和交易日曆算佔位：
  期限、已經過幾個交易日、還剩幾個交易日，狀態寫「自動檢查還沒接上」；過了期限還沒有結果就寫「期限已到，還沒判定」、列進要你看的事。
- 不放任何回測或演練的績效數字：每條檢查只用白話說它在看什麼。檔案裡的數字欄位（跌幅、PF、落後幾個百分點）不帶到網站，
  只帶進度（交易日、出場筆數）、狀態和 forward.py 照登記範本寫的白話說明（plain）。
- 網站每天照算的兩條規則（ETF 換檔、QQQ 200 日線）只列狀態，不帶 plain：那段白話含「那份錢放 0050」這類對真錢的說法，
  協調者裁定網站不對真錢做任何買賣或比例建議。

不 import fastapi／sqlalchemy；web/api.py 只讀檔、讀休市日，再呼叫這裡。
"""

from __future__ import annotations

from datetime import date, timedelta

from twswing.data.us import nyse_open
from twswing.siteinfo import ROOT, load_json
from twswing.sitenames import display_name
from twswing.status import EXPERIMENTS
from twswing.status import experiment as status_experiment

WINDOWS_PATH = ROOT / "config" / "forward_windows.json"
STATUS_PATH = ROOT / "results" / "forward_status.json"

EXPERIMENT_IDS = ("breakout", "core_satellite", "qld_vol")
RULE_IDS = ("etf", "qqq_200ma")
START_TEXT = "自動檢查還沒接上"  # 不寫月份：什麼時候接上還沒定
EXPIRED_TEXT = "期限已到，還沒判定"
NOT_ADVICE = "網站不對你的真錢做任何買賣建議。"

INTRO = ("前瞻檢查：規則在登記那天就寫死，之後每天照規則往前算，看它在「登記之後才發生的行情」裡表現怎樣。"
         "和回測不一樣：回測是拿過去的資料算，事後可以一直挑；前瞻是規則先定好才開始算，沒辦法事後挑。"
         "這頁只寫每條檢查在看什麼、還剩多久，不放回測或演練的績效數字。")
DISCLOSURE = ("期滿「全部過」只代表可以開始談要不要用真錢，不是建議投入；"
              "這套檢查本身也分不太出好壞（過的機會有多大，還沒算出來）。碰到條件時網站只標「碰到條件，等你決定」，你說好之前什麼都不改。")

DISCLOSURE_FILE = ("期滿「通過」只代表可以開始談要不要用真錢，不是建議投入。碰到條件、沒通過、無法判定，網站都只標出來，你說好之前什麼都不改。"
                   "台股平日的進度是用當天的收盤先暫算，每週日用完整資料重算一次，那次才算數。")

# 每條檢查在看什麼（spec-v3 3.3、3.4、2.2 的白話版）；只寫規則，不寫回測或演練的數字
CHECKS = (
    {"key": "period", "title": "跑滿期限", "text": "每個交易日都要算到，跑到期限那天才判定；中途不會提早說「過了」。"},
    {"key": "trades", "title": "交易次數夠不夠",
     "text": "期滿時要有至少 30 筆從買進到全部賣掉的完整交易，太少就分不出是本事還是運氣。QLD 版只在兩種部位之間換，不看次數。"},
    {"key": "price", "title": "模擬的成交價對不對",
     "text": "模擬用的開盤價要和另一家資料來源的開盤價對得起來。對不起來就不過；找不到另一家資料才寫「無法判定」，原因是資料，不是策略。"
             "這條只決定 QLD 版，另外兩個只列出來參考。"},
    {"key": "pf", "title": "賺的比賠的多",
     "text": "所有賺錢的交易加起來，要比賠錢的加起來多一成以上（這個比值叫獲利因子）。"},
    {"key": "bench", "title": "跟一直抱著比",
     "text": "同一段期間，每年平均報酬至少要有比較對象的一半：台股比一直抱 0050（加買個股的那個另外還要比「七成照 ETF 切換規則、三成一直抱 0050」），QLD 版比一直抱 QQQ。"},
    {"key": "tail", "title": "沒有比回測裡最差的那一段還差",
     "text": "拿回測裡同樣長度的每一段來排，前瞻這段不能比最差的那一成還差；扣掉比較對象之後再比一次，也一樣。"},
    {"key": "exit", "title": "中途退場條件",
     "text": "期中每天或每個月底看三條：從最高點跌太深、最近 12 個月賺的不夠賠的、連續落後比較對象太多。碰到任何一條就建議移除這個模擬實驗，等你決定，不影響真錢。"},
    {"key": "live", "title": "談真錢前還要先做到的事",
     "text": "就算期滿全部過，也要先讓網站的模擬帳戶每天準時自己跑滿一段時間、和重算的結果對得起來，才會開始談；QLD 版沒有網站模擬帳戶，要另外先跑。"},
)

# 每個實驗的白話補充（不含任何數字）
EXTRA = {
    "breakout": "核心加衛星的三成個股也是用它。",
    "core_satellite": "七成照 ETF 切換規則、三成用新高突破的個股；新高突破沒過，它也不會過。",
    "qld_vol": "美股沒有網站模擬帳戶，正式成績要用重放（照規則把每一天重算一遍）算。",
}
RULE_TEXT = {
    "etf": "ETF 切換規則：每個月底看一次有沒有落後一直抱 0050 太多。",
    "qqq_200ma": "QQQ 200 日線：只報告，不會變成正式事件。",
}
RULE_WAITING = {"etf": "第一次是 12/31，自動檢查接上後才算得出來。"}
ETF_DECIDE = "要決定的是網站模擬裡這條規則要不要改，不是叫你買賣你的 0050／00631L；你說好之前什麼都不改。"


def _md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}"


def _slash(d: str) -> str:
    return d.replace("-", "/")


# ---------- 期限 ----------

def windows(cfg: dict | None) -> dict[str, dict]:
    """設定檔 → {id: {market, since, until, months, basis}}；格式不對的那一項不收（就會用備援）。"""
    out = {}
    for k, v in ((cfg or {}).get("experiments") or {}).items():
        if not isinstance(v, dict):
            continue
        since, until, months = v.get("since"), v.get("until"), v.get("months")
        try:
            date.fromisoformat(since)
            date.fromisoformat(until)
        except (TypeError, ValueError):
            continue
        if until <= since or type(months) is not int or months <= 0:
            continue
        out[k] = {"market": v.get("market") or ("us" if k == "qld_vol" else "tw"), "since": since, "until": until,
                  "months": months, "basis": str(v.get("basis") or "")}
    return out


def experiment(key: str, cfg: dict | None) -> dict | None:
    """模擬實驗的登記日和到期日（網站各頁用這個，不用 status.experiment）。不是模擬實驗就是 None。

    設定檔有這一項就照設定檔；沒有（檔案壞掉、少一項）才退回 status.py 的 6 個月，並標 fallback。"""
    w = windows(cfg).get(key)
    if w:
        return {"since": w["since"], "until": w["until"], "months": w["months"], "basis": w["basis"]}
    old = status_experiment(key)
    if old is None:
        return None
    return {**old, "basis": "讀不到期限設定檔，暫時照 status.py 的 6 個月", "fallback": True}


# ---------- 交易日曆 ----------

def is_trading_day(d: date, market: str, tw_holidays: set[str]) -> bool:
    if market == "us":
        return nyse_open(d.isoformat())
    return d.weekday() < 5 and d.isoformat() not in tw_holidays


def trading_days(after: str, until: str, market: str, tw_holidays: set[str]) -> list[str]:
    """after（不含）到 until（含）之間的交易日，由舊到新。美股照紐約證交所規則；台股照週末和休市日。"""
    d, end, out = date.fromisoformat(after) + timedelta(days=1), date.fromisoformat(until), []
    while d <= end:
        if is_trading_day(d, market, tw_holidays):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def holidays_known(market: str, tw_holidays: set[str], since: str, until: str) -> bool:
    """算得準不準：台股休市日要有期間每一年的資料（證交所通常 12 月才公布明年）；美股照規則算，一律準。
    12 月才登記的，那一年只剩幾天、休市日已經寫在 trading_calendar.KNOWN_CLOSED，不用那一年的整張表
    （證交所的表到 12 月就只剩明年的，永遠湊不到，會一直說「還不知道明年的假日」）。"""
    if market == "us":
        return True
    first, last = int(since[:4]), int(until[:4])
    years = range(first + (since[5:7] == "12" and last > first), last + 1)
    # 每年至少 5 天才算有那一年的休市表（只存了元旦不算）
    return all(sum(h.startswith(str(y)) for h in tw_holidays) >= 5 for y in years)


# ---------- 佔位（還沒有 forward_status.json） ----------

def placeholder_row(key: str, win: dict, today: str, tw_holidays: set[str], paused: bool = True) -> dict:
    market = win.get("market") or ("us" if key == "qld_vol" else "tw")
    asof = min(today, win["until"])
    done = len(trading_days(win["since"], asof, market, tw_holidays)) if asof > win["since"] else 0
    left = len(trading_days(max(today, win["since"]), win["until"], market, tw_holidays))
    exact = holidays_known(market, tw_holidays, win["since"], win["until"])
    name = display_name(key)
    approx = "" if exact else "（還不知道明年的國定假日，先照平日算，會多算幾天）"
    expired = today > win["until"]  # 期限當天還不算；過了還沒有結果就要有人來判定
    progress = (f"{'網站資料暫停到 1 月，所以還沒開始檢查' if paused else '檢查結果還沒產生'}；{START_TEXT}，"
                f"{'期限已經到了，還沒判定過不過' if expired else '期滿才判定過不過'}。")
    plain = (f"{name}（模擬，不是真錢）：{_md(win['since'])} 起算，期限到 {_slash(win['until'])}（{win['months']} 個月）。"
             f"已經過了 {done} 個交易日，還有 {left} 個交易日{approx}。{progress}"
             f"{EXTRA.get(key, '')}")
    return {"id": key, "name": name, "market": market, "since": win["since"], "until": win["until"],
            "months": win["months"], "basis": win.get("basis", ""), "days_done": done, "days_left": left,
            "exact": exact, "state": "expired" if expired else "waiting",
            "state_text": EXPIRED_TEXT if expired else START_TEXT, "needs_user": expired, "plain": plain,
            "trades": None, "source": "placeholder"}


# ---------- 有 forward_status.json ----------

def file_rows(status_file) -> dict[str, dict]:
    """forward_status.json 接受三種樣子：列的清單、{"strategies"/"rows": [...]}、{id: 列}。回傳 {id: 列}。"""
    if isinstance(status_file, dict):
        rows = status_file.get("strategies") or status_file.get("rows")
        if rows is None:
            rows = [dict(v, id=v.get("id", k)) for k, v in status_file.items() if isinstance(v, dict)]
    else:
        rows = status_file
    out = {}
    for r in rows or []:
        if isinstance(r, dict) and isinstance(r.get("id"), str):
            out[r["id"]] = r
    return out


# 期滿沒過、無法判定的每一條，說成他看得懂的一句（{b}＝比較對象）；和 forward.e9_verdict 的檢查代號對應
BENCH_NAMES = {"0050": "一直抱 0050", "QQQ": "一直抱 QQQ", "comp": "七成 ETF 切換規則＋三成 0050"}
FAILED = {
    "C1": "有交易日沒算到", "C4": "模擬的成交價跟另一家對不上",
    "C5": "賺的沒有比賠的多一成", "C6": "年報酬不到{b} 的一半", "C7": "比過去最差的那一成還差",
    "C8": "跟{b} 比，差得比過去最差的那一成還多", "C9": "中途碰到退場條件", "C10": "網站帳戶沒照規則下單", "C11": "有資料問題沒解決",
}
HIT = {"dd": "從最高點跌太深", "pf12": "最近 12 個月賺的不夠賠的", "lag_a": "連續 6 個月底落後{b} 太多", "lag_b": "近半年落後{b} 太多"}
STALE_DAYS = 3  # 超過幾個交易日沒算就要講


def _bench(b) -> str:
    return BENCH_NAMES.get(str(b), str(b))


def _failed_text(key: str) -> str:
    if key.startswith("LINK:"):
        return f"{display_name(key.split(':', 1)[1])}沒過，它也不算過"
    k, _, b = key.partition(":")
    return FAILED.get(k, k).format(b=_bench(b))


def _triggers(row: dict) -> list[dict]:
    return [t for t in (row.get("e10") or {}).get("triggers") or [] if isinstance(t, dict) and t.get("kind") in HIT and t.get("date")]


def _hit_lines(row: dict) -> list[str]:
    late = set(row.get("backfilled_dates") or [])
    return [f"{_md(t['date'])} {HIT[t['kind']].format(b=_bench(t.get('bench')))}{'（事後補算）' if t['date'] in late else ''}"
            for t in _triggers(row)]


def _state(row: dict, today: str = "") -> tuple[str, str]:
    """檔案裡的一列 → (state, 網站上的狀態)。先看退場條件，再看期滿結果；期滿了資料還沒齊就是「等資料」。
    台股平日是暫算的：碰到條件先不算數，週末用完整資料算出來一樣才算。"""
    e9 = row.get("e9") or {}
    s9 = e9.get("state") or "pending"
    hit = ((row.get("e10") or {}).get("state") or "ok") == "triggered" or bool(row.get("needs_user"))
    end = (row.get("window") or {}).get("end") or ""
    if hit and s9 == "pending":
        return ("maybe", "暫算碰到退場條件，週日再算一次") if row.get("provisional_trigger") else ("needs_user", "碰到退場條件，等你決定")
    if s9 == "pass":
        return "pass", "期滿，通過"
    if s9 == "fail":
        return "fail", "期滿，沒通過"
    if s9 == "undetermined" and e9.get("final") is not False:
        return "undetermined", "期滿，無法判定"
    if s9 == "undetermined" or (end and today > end and row.get("kind") != "live"):
        return "waiting_data", "期滿，等資料補齊"
    return "checking", "進行中"


def _int(x) -> int | None:
    return x if type(x) is int and x >= 0 else None


def _lines(row: dict, state: str) -> list[str]:
    """狀態底下那一兩列：碰到哪一條、哪一條沒過、為什麼判不了。只寫是哪一條，不寫數字多少。"""
    out = _hit_lines(row)
    e9 = row.get("e9") or {}
    if state == "fail":  # 交易不到 30 筆那條，上面「出場幾筆」已經看得到
        shown = {"C3"} | ({"C9"} if out else set())
        out += [_failed_text(k) for k in e9.get("failed") or [] if k not in shown]
    if state == "undetermined":
        ex = row.get("execution") or {}
        out.append(f"資料不夠：{ex['fills']} 筆成交只有 {ex['verified']} 筆查得到另一家的開盤價" if ex.get("state") == "unverified"
                   and _int(ex.get("fills")) and _int(ex.get("verified")) is not None else "資料不夠，不是規則的問題")
    if row.get("proposed_status") == "removed":
        out.append("規則建議停掉這個模擬，要不要停跟 Claude 說（不用買賣）")
    elif state == "pass":
        out.append("模擬達標，不是叫你買")
    return out


def _stale(through: str | None, market: str, today: str, hol: set[str], end: str | None) -> bool:
    if not through or (end and through >= end):
        return False
    return len(trading_days(through, min(today, end) if end else today, market, hol)) > STALE_DAYS


def experiment_from_file(key: str, row: dict, win: dict | None, today: str = "", tw_holidays: set[str] | None = None) -> dict:
    """forward_status.json 的一列 → 網站的一列。只帶進度、狀態、哪一條、白話（plain）；跌幅、PF、落後幾點這些數字欄位不帶。"""
    w = row.get("window") or {}
    since = w.get("start") or (win or {}).get("since")
    until = w.get("end") or (win or {}).get("until")
    market = (win or {}).get("market") or ("us" if key == "qld_vol" else "tw")
    state, text = _state(row, today)
    through = row.get("data_through") or None
    if state == "checking" and today and _stale(through, market, today, set(tw_holidays or ()), until):
        state, text = "stale", f"停在 {_md(through)}，後面還沒算"
    trades = None
    for p in (row.get("e9") or {}).get("progress") or []:
        if isinstance(p, dict) and p.get("id") == "C3" and _int(p.get("value")) is not None and _int(p.get("limit")):
            trades = {"done": p["value"], "need": p["limit"]}
    return {"id": key, "name": display_name(key), "market": market, "since": since, "until": until,
            "months": (win or {}).get("months"), "basis": (win or {}).get("basis", ""),
            "days_done": _int(w.get("trading_days_done")), "days_left": _int(w.get("trading_days_left")),
            "exact": True, "state": state, "state_text": text, "lines": _lines(row, state),
            "needs_user": state in ("needs_user", "pass", "fail", "undetermined"),
            "plain": str(row.get("plain") or ""), "trades": trades, "data_through": through,
            "provisional": row.get("provisional") is True, "formal_through": row.get("formal_through"), "source": "file"}


def rule_row(key: str, row: dict | None, today: str = "", tw_holidays: set[str] | None = None) -> dict:
    """網站每天照算的兩條規則：只列狀態，不帶 plain（含對真錢的說法），也不帶任何數字。
    QQQ 那條照 B6：只報告，不產生正式事件（不算進要你決定的事）。"""
    if row is None:
        return {"id": key, "name": display_name(key), "state": "waiting", "state_text": START_TEXT,
                "needs_user": False, "text": f"{RULE_TEXT[key]}{RULE_WAITING.get(key, '')}{NOT_ADVICE}", "source": "placeholder"}
    state, text = _state(row, today)
    through = row.get("data_through") or None
    if state == "checking" and today and _stale(through, "us" if key == "qqq_200ma" else "tw", today, set(tw_holidays or ()), None):
        state, text = "stale", f"停在 {_md(through)}，後面還沒算"
    extra, lines = "", _hit_lines(row)
    if state == "needs_user":
        if key == "qqq_200ma":
            state, text = "report_only", "碰到條件（只報告）"
        else:
            extra, lines = ETF_DECIDE, [*lines, "網站模擬的規則要不要改，跟 Claude 說（不用買賣）"]
    return {"id": key, "name": display_name(key), "state": state, "state_text": text, "lines": lines,
            "needs_user": state == "needs_user", "text": f"{RULE_TEXT[key]}{extra}{NOT_ADVICE}", "data_through": through,
            "provisional": row.get("provisional") is True, "formal_through": row.get("formal_through"), "source": "file"}


def forward_view(status_file, cfg: dict | None, today: str, tw_holidays: set[str] | None = None,
                 paused: bool = True) -> dict:
    """/api/forward 的內容。status_file：results/forward_status.json 讀出來的（沒有就是 None）；
    cfg：config/forward_windows.json；today：台北的今天（YYYY-MM-DD）；tw_holidays：資料庫存的台股休市日；
    paused：資料暫停公告還在顯示（siteinfo.notice_state）。"""
    hol = set(tw_holidays or ())
    rows = file_rows(status_file) if status_file is not None else {}
    formal = (((status_file.get("markets") if isinstance(status_file, dict) else None) or {}).get("tw") or {}).get("formal_through")
    rows = {k: {**r, "formal_through": formal} if r.get("provisional") else r for k, r in rows.items()}
    exps = []
    for key in EXPERIMENT_IDS:
        win = experiment(key, cfg)
        if win is not None:
            win = {**windows(cfg).get(key, {}), **win, "market": (windows(cfg).get(key) or {}).get("market")
                   or ("us" if key == "qld_vol" else "tw")}
        if key in rows:
            exps.append(experiment_from_file(key, rows[key], win, today, hol))
        elif win is not None:
            exps.append(placeholder_row(key, win, today, hol, paused))
    rules = [rule_row(k, rows.get(k), today, hol) for k in RULE_IDS]
    return {"source": "file" if rows else "placeholder", "start_text": START_TEXT, "intro": INTRO,
            "disclosure": DISCLOSURE if not rows else DISCLOSURE_FILE, "checks": [dict(c) for c in CHECKS], "experiments": exps, "rules": rules,
            "needs_user": sum(1 for r in exps + rules if r["needs_user"]), "today": today}


def registered_ids() -> tuple[str, ...]:
    """status.py 登記的模擬實驗（測試用來核對設定檔沒有漏）。"""
    return tuple(EXPERIMENTS)


def load(cfg_path=WINDOWS_PATH) -> dict | None:
    return load_json(cfg_path)
