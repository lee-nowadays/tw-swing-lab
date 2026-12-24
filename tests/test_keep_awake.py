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
    takes＝每日更新要跑幾分鐘；fail＝前幾次呼叫出錯；drop＝前幾次按的每日更新被取消（排隊時被擠掉）。"""

    def __init__(self, clock, runs=(), takes=4, fail=(), drop=0):
        super().__init__("o/r", "t")
        self.clock, self.runs, self.takes, self.fail, self.drop = clock, list(runs), takes, list(fail), drop
        self.pressed = []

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
            self.pressed.append((f"{now.astimezone(k.TAIPEI):%H:%M}", wf, body["inputs"]))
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
            busy = conclusion is None and now - t < timedelta(minutes=self.takes)
            out.append({"status": "in_progress" if busy else "completed",
                        "conclusion": None if busy else conclusion or "success"})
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
        ("20:10", k.GUARD, {"final": "false"}), ("21:30", k.DAILY, {"force": "false"}),
        ("22:10", k.GUARD, {"final": "false"}), ("22:40", k.DASHBOARD, {}), ("23:40", k.GUARD, {"final": "true"}),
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
        ("18:30", k.DAILY), ("19:30", k.DAILY), ("20:10", k.GUARD), ("21:30", k.DAILY), ("22:10", k.GUARD),
        ("22:40", k.DASHBOARD), ("23:40", k.GUARD)]


def test_late_start_catches_up_once():
    """12/24 那天 20:57 才輪到：只補按一次每日更新，保險流程下一輪再看。"""
    gh, _, end = simulate("2026-12-24T20:57:00")
    assert [p[:2] for p in gh.pressed[:3]] == [("20:57", k.DAILY), ("21:07", k.GUARD), ("21:37", k.DAILY)]
    assert gh.pressed[-1] == ("23:47", k.GUARD, {"final": "true"})
    assert end >= at("2026-12-25T00:30:00")


def test_final_guard_waits_for_daily():
    """最後一次檢查會推播「還沒進來」：每日更新沒按成、或還在跑，都要先等。"""
    gh, _, _ = simulate("2026-12-28T23:45:00", fail=[k.DAILY])
    assert [p[:2] for p in gh.pressed] == [("23:45", k.DASHBOARD), ("23:55", k.DAILY), ("00:05", k.GUARD)]
    gh, _, _ = simulate("2026-12-28T23:41:00", takes=25)
    assert [p[:2] for p in gh.pressed] == [("23:41", k.DAILY), ("23:41", k.DASHBOARD), ("00:11", k.GUARD)]


def test_does_not_press_twice():
    done = at("2026-12-28T23:41:00")
    ran = [(w, done, "workflow_dispatch", None) for w in (k.DAILY, k.GUARD, k.DASHBOARD)]
    assert simulate("2026-12-28T23:45:00", ran)[0].pressed == []
    # 晚到的排程跑過保險流程：可能不是最後那次，還是要按
    ran[1] = (k.GUARD, done, "schedule", None)
    assert [p[:2] for p in simulate("2026-12-28T23:45:00", ran)[0].pressed] == [("23:45", k.GUARD)]


def test_cancelled_run_is_pressed_again():
    gh, _, _ = simulate("2026-12-28T18:30:00", drop=1)
    assert [p[:2] for p in gh.pressed[:3]] == [("18:30", k.DAILY), ("19:00", k.DAILY), ("19:30", k.DAILY)]


def test_weekend_only_keeps_awake():
    gh, pings, _ = simulate("2026-12-26T17:00:00")  # 週六
    assert gh.pressed == [("22:30", k.SELF, {})] and len(pings) == 33
    assert k.due(at("2026-12-26T00:10:00"))  # 週五過了午夜還算週五
    assert not k.due(at("2026-12-28T00:10:00"))  # 週日過了午夜


def test_start_at_night_waits_for_morning():
    """20:00 的排程晚到凌晨才開始：不叫醒後端，等到 08:00；太久就先交棒。"""
    gh, pings, _ = simulate("2026-12-28T04:00:00")
    assert pings[0] == at("2026-12-28T08:00:00") and gh.pressed == [("09:30", k.SELF, {})]
    gh, pings, _ = simulate("2026-12-28T01:00:00")
    assert pings == [] and gh.pressed == [("06:30", k.SELF, {})]


def test_handover_before_six_hours_and_retries():
    gh, _, end = simulate("2026-12-28T08:00:00", fail=[k.SELF])
    assert gh.pressed == [("13:40", k.SELF, {})]
    assert end - at("2026-12-28T08:00:00") < timedelta(minutes=358)


def test_api_error_retries_next_tick():
    gh, _, _ = simulate("2026-12-28T18:30:00", fail=[k.DAILY])
    assert gh.pressed[0][:2] == ("18:40", k.DAILY)


def test_slots_match_workflow_schedules():
    """時間和各 workflow 的排程一致；按的 input 也真的存在。"""
    for h, m, wf, inputs in k.SLOTS:
        text = (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8")
        assert f'cron: "{m} {h - 8} * * 1-5"' in text, (h, m, wf)
        for name in inputs:
            assert f"      {name}:\n" in text
    text = (ROOT / ".github" / "workflows" / k.SELF).read_text(encoding="utf-8")
    assert "actions: write" in text and "workflow_dispatch:" in text and "keep-awake-${{ github.ref }}" in text
