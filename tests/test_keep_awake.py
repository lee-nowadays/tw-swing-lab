"""scripts/keep_awake.py：晚上準時按每日更新（不靠 GitHub 的排程）。不連網。"""

import http.client
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("keep_awake", ROOT / "scripts" / "keep_awake.py")
k = importlib.util.module_from_spec(spec)
spec.loader.exec_module(k)


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=k.TAIPEI)


class FakeApi(k.GitHub):
    """假的 GitHub API：照真的網址查詢條件回答，按下去就多一筆執行。
    takes＝每日更新要跑幾分鐘（60 以上＝到上限被停掉）；fail＝前幾次呼叫出錯；
    drop＝前幾次按的每日更新還沒跑就被取消（排隊時被擠掉）；queued＝在跑的都顯示成排隊中。"""

    queued = False

    def __init__(self, clock, runs=(), takes=4, fail=(), drop=0):
        super().__init__("o/r", "t")
        self.clock, self.runs, self.takes, self.fail, self.drop = clock, list(runs), takes, list(fail), drop
        self.pressed, self.forward = [], []  # 前瞻檢查另外記，下面有自己的測試

    def _call(self, path, body=None):
        if self.fail and self.fail[0] in path:
            self.fail.pop(0)
            raise http.client.IncompleteRead(b"")
        wf, _, rest = path.partition("/")
        now = self.clock()
        if body is not None:
            assert rest == "dispatches" and body["ref"] == "main"
            cancelled = wf == k.DAILY and self.drop > 0
            self.drop -= cancelled
            self.runs.append((wf, now, "workflow_dispatch", "cancelled" if cancelled else None))
            (self.forward if wf in (k.FORWARD, k.FORWARD_US) else self.pressed).append((f"{now.astimezone(k.TAIPEI):%H:%M}", wf, body["inputs"]))
            return {}
        q = dict(x.split("=", 1) for x in rest.partition("?")[2].split("&") if x)
        assert q["branch"] == "main"
        out = []
        for w, t, event, conclusion in self.runs:
            if w != wf or ("event" in q and q["event"] != event):
                continue
            if "created" in q:
                since = datetime.strptime(q["created"], "%%3E%%3D%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                if t < since:
                    continue
            if t == now:
                continue  # 剛按下去的，清單上還看不到
            takes = timedelta(minutes=min(self.takes, 60) if w == k.DAILY else 1)
            busy = conclusion is None and now - t < takes
            end = now if busy else t if conclusion == "cancelled" else t + takes
            done = "cancelled" if w == k.DAILY and self.takes >= 60 else "success"
            out.append({"status": ("queued" if self.queued else "in_progress") if busy else "completed",
                        "conclusion": None if busy else conclusion or done,
                        "run_started_at": f"{t.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}",
                        "updated_at": f"{end.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}"})
        return {"workflow_runs": out}


def simulate(start, runs=(), **kw):
    """從 start 跑到這一棒結束，不真的等。"""
    t = {"now": at(start)}
    gh = FakeApi(lambda: t["now"], runs, **kw)
    pings = []

    def sleep(s):
        t["now"] += timedelta(seconds=s)
    k.main(gh, clock=lambda: t["now"], sleep=sleep, ping=lambda: pings.append(t["now"]) or "200")
    return gh, pings, t["now"]


def test_presses_on_time():
    gh, pings, _ = simulate("2026-12-28T18:20:00")
    assert gh.pressed == [
        ("18:30", k.DAILY, {"force": "false"}), ("19:30", k.DAILY, {"force": "false"}),
        ("19:50", k.OVERNIGHT, {}), ("20:10", k.GUARD, {"final": "false"}), ("21:10", k.OVERNIGHT, {}),
        ("21:30", k.DAILY, {"force": "false"}), ("22:10", k.GUARD, {"final": "false"}), ("22:20", k.OVERNIGHT, {}), ("22:40", k.DASHBOARD, {}), ("23:40", k.GUARD, {"final": "true"}),
        ("23:50", k.SELF, {})]
    assert max(pings) < at("2026-12-28T23:00:00")


def test_whole_day_by_handover():
    """一棒接一棒：每個時間只按一次，00:30 結束。"""
    start, runs, pressed = "2026-12-28T08:00:00", [], []
    for _ in range(6):
        gh, _, end = simulate(start, runs)
        runs, pressed = gh.runs, pressed + [p[:2] for p in gh.pressed]
        if gh.pressed[-1:] != [(f"{end:%H:%M}", k.SELF, {})]:
            break
        start = end.isoformat()[:19]
    assert end == at("2026-12-29T00:30:00")
    assert [p for p in pressed if p[1] != k.SELF] == [
        ("08:10", k.OVERNIGHT), ("12:50", k.OVERNIGHT_AI), ("13:10", k.OVERNIGHT_AI), ("18:30", k.DAILY), ("19:30", k.DAILY), ("19:50", k.OVERNIGHT), ("20:10", k.GUARD), ("21:10", k.OVERNIGHT),
        ("21:30", k.DAILY), ("22:10", k.GUARD), ("22:20", k.OVERNIGHT), ("22:40", k.DASHBOARD), ("23:40", k.GUARD),
        ("00:10", k.OVERNIGHT)]


def test_late_start_catches_up_once():
    """12/24 那天 20:57 才輪到：只補按一次每日更新，保險流程下一輪再看。"""
    us = ("us-daily.yml", at("2026-12-24T06:35:00"), "schedule", None)
    gh, _, end = simulate("2026-12-24T20:57:00", [us])
    assert [p[:2] for p in gh.pressed[:5]] == [
        ("20:57", k.DAILY), ("21:07", k.OVERNIGHT), ("21:07", k.GUARD), ("21:17", k.OVERNIGHT), ("21:37", k.DAILY)]
    assert gh.pressed[-2:] == [("23:47", k.GUARD, {"final": "true"}), ("00:17", k.OVERNIGHT, {})]
    assert end >= at("2026-12-25T00:30:00")


def test_final_guard_waits_for_daily():
    """最後一次檢查會推播「還沒進來」：每日更新沒按成、或還在跑，都要先等。"""
    gh, _, _ = simulate("2026-12-28T23:45:00", fail=[k.DAILY])
    assert [p[:2] for p in gh.pressed] == [("23:45", k.DASHBOARD), ("23:55", k.DAILY), ("00:05", k.OVERNIGHT), ("00:05", k.GUARD), ("00:15", k.OVERNIGHT)]
    gh, _, _ = simulate("2026-12-28T23:41:00", takes=25)
    assert [p[:2] for p in gh.pressed] == [("23:41", k.DAILY), ("23:41", k.DASHBOARD), ("00:11", k.OVERNIGHT), ("00:11", k.GUARD)]


def test_final_guard_waits_while_daily_is_queued(monkeypatch):
    monkeypatch.setattr(FakeApi, "queued", True)
    gh, _, _ = simulate("2026-12-28T23:41:00", takes=25)
    assert [p[:2] for p in gh.pressed] == [("23:41", k.DAILY), ("23:41", k.DASHBOARD), ("00:11", k.OVERNIGHT), ("00:11", k.GUARD)]


def test_final_guard_waits_when_daily_was_dropped():
    """每日更新剛按就被擠掉：不能先說「還沒進來」，要再按一次、跑完才看。"""
    for start, again, last in (("23:15", "23:45", "23:55"), ("23:25", "23:55", "00:05")):
        gh, _, _ = simulate(f"2026-12-28T{start}:00", drop=1)
        daily = [p[0] for p in gh.pressed if p[1] == k.DAILY]
        final = [p[0] for p in gh.pressed if p[1] == k.GUARD and p[2] == {"final": "true"}]
        assert daily == [start, again] and final == [last]


def test_guard_never_goes_out_with_a_fresh_daily():
    """同一輪要按每日更新時，保險流程一定等下一輪（剛按的在清單上還看不到）。"""
    gh, _, _ = simulate("2026-12-28T21:31:00")
    assert [p[:2] for p in gh.pressed[:3]] == [("21:31", k.DAILY), ("21:41", k.OVERNIGHT), ("21:41", k.GUARD)]


def test_hanging_daily_does_not_silence_the_guard():
    """每日更新每次都跑到 60 分鐘上限（12/22 有兩次）：不一直重按，保險流程照樣會說。"""
    gh, _, _ = simulate("2026-12-28T19:00:00", takes=60)
    assert len([p for p in gh.pressed if p[1] == k.DAILY]) <= 3
    assert gh.pressed[-1][1:] in ((k.SELF, {}), (k.GUARD, {"final": "true"}), (k.OVERNIGHT, {}))
    assert ("23:40", k.GUARD, {"final": "true"}) in gh.pressed
    # 一直排不上（每次都被取消）：按兩次就不等了
    gh, _, _ = simulate("2026-12-28T21:30:00", drop=99)
    assert len([p for p in gh.pressed if p[1] == k.DAILY]) == k.MAX_PRESS
    assert ("23:40", k.GUARD, {"final": "true"}) in gh.pressed


def test_overnight_waits_for_daily():
    """隔日沖要用當天收齊的資料：每日更新還在跑就等，跑完下一輪才按。"""
    gh, _, _ = simulate("2026-12-28T19:30:00", takes=45)
    assert [p[:2] for p in gh.pressed[:2]] == [("19:30", k.DAILY), ("20:20", k.OVERNIGHT)]


def test_morning_overnight_is_not_pressed_late():
    """08:10 那次是記昨天的，09:00 以後按也沒用。"""
    assert [p[1] for p in simulate("2026-12-28T08:55:00")[0].pressed[:1]] == [k.OVERNIGHT]
    assert simulate("2026-12-28T09:00:00")[0].pressed == [("12:50", k.OVERNIGHT_AI, {}), ("13:10", k.OVERNIGHT_AI, {}), ("14:30", k.SELF, {})]


def test_noon_ai_is_not_pressed_after_the_deadline():
    """AI 版 13:25 以前要存好：13:20 以後才輪到就不按，也不補。"""
    assert [p[1] for p in simulate("2026-12-28T13:15:00")[0].pressed[:1]] == [k.OVERNIGHT_AI]
    assert k.OVERNIGHT_AI not in [p[1] for p in simulate("2026-12-28T13:20:00")[0].pressed]


def test_does_not_press_twice():
    done = at("2026-12-28T23:41:00")
    ran = [(w, done, "workflow_dispatch", None) for w in (k.DAILY, k.GUARD, k.DASHBOARD, k.OVERNIGHT)]
    assert simulate("2026-12-28T23:45:00", ran)[0].pressed == [("00:15", k.OVERNIGHT, {})]
    # 晚到的排程跑過保險流程：可能不是最後那次，還是要按
    ran[1] = (k.GUARD, done, "schedule", None)
    assert [p[:2] for p in simulate("2026-12-28T23:45:00", ran)[0].pressed] == [("23:45", k.GUARD), ("00:15", k.OVERNIGHT)]


def test_cancelled_run_is_pressed_again():
    gh, _, _ = simulate("2026-12-28T18:30:00", drop=1)
    assert [p[:2] for p in gh.pressed[:3]] == [("18:30", k.DAILY), ("19:00", k.DAILY), ("19:30", k.DAILY)]


def test_weekend_only_keeps_awake():
    us = ("us-daily.yml", at("2026-12-26T06:35:00"), "schedule", None)  # 週六早上有美股更新
    gh, pings, _ = simulate("2026-12-26T17:00:00", [us])  # 週六
    assert gh.pressed == [("22:30", k.SELF, {})] and len(pings) == 33
    assert k.due(at("2026-12-26T00:10:00"))  # 週五過了午夜還算週五
    assert not k.due(at("2026-12-28T00:10:00"))  # 週日過了午夜


def test_start_at_night_waits_for_morning():
    """20:00 的排程晚到凌晨才開始：不叫醒後端，等到 08:00；太久就先交棒。"""
    gh, pings, _ = simulate("2026-12-28T04:00:00")
    assert pings[0] == at("2026-12-28T08:00:00") and gh.pressed == [("08:10", k.OVERNIGHT, {}), ("09:30", k.SELF, {})]
    gh, pings, _ = simulate("2026-12-28T01:00:00")
    assert pings == [] and gh.pressed == [("06:30", k.SELF, {})]


def test_handover_before_six_hours_and_retries():
    gh, _, end = simulate("2026-12-28T08:00:00", fail=[k.SELF])
    assert gh.pressed == [("08:10", k.OVERNIGHT, {}), ("12:50", k.OVERNIGHT_AI, {}), ("13:10", k.OVERNIGHT_AI, {}), ("13:40", k.SELF, {})]
    assert end - at("2026-12-28T08:00:00") < timedelta(minutes=358)


def test_api_error_retries_next_tick():
    gh, _, _ = simulate("2026-12-28T18:30:00", fail=[k.DAILY])
    assert gh.pressed[0][:2] == ("18:40", k.DAILY)


def test_slots_match_workflow_schedules():
    """時間和各 workflow 的排程一致；按的 input 也真的存在。"""
    for h, m, wf, inputs in k.SLOTS:
        text = (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8")
        days = [d + 1 - (h < 8) for d in k.WEEKDAYS.get(wf, range(5))]  # 清晨的是前一天的 UTC
        assert f'cron: "{m} {(h - 8) % 24} * * {days[0]}-{days[-1]}"' in text, (h, m, wf)
        for name in inputs:
            assert f"      {name}:\n" in text
    text = (ROOT / ".github" / "workflows" / k.SELF).read_text(encoding="utf-8")
    assert "actions: write" in text and "workflow_dispatch:" in text and "keep-awake-${{ github.ref }}" in text


def test_forward_check_waits_for_daily_and_says_when_it_is_the_last():
    gh, _, _ = simulate("2026-12-28T20:15:00", takes=25)
    assert gh.forward[0][:2] == ("20:45", k.FORWARD) and gh.forward[-1][1:] == (k.FORWARD, {"last": "true"})
    gh, _, _ = simulate("2026-12-29T08:00:00")
    assert gh.forward[0] == ("08:00", k.FORWARD_US, {"last": "false"}) and ("10:40", k.FORWARD_US, {"last": "true"}) in gh.forward
    gh, _, _ = simulate("2026-12-27T17:00:00")  # 週日的正式那次接在「下載資料」後面，不用按
    assert gh.forward == []


def test_late_scheduled_forward_does_not_replace_the_last_one():
    late = [(k.FORWARD, at("2026-12-28T23:22:00"), "schedule", None), (k.DAILY, at("2026-12-28T21:35:00"), "schedule", None)]
    gh, _, _ = simulate("2026-12-28T23:25:00", late)
    assert (k.FORWARD, {"last": "true"}) in [p[1:] for p in gh.forward]
