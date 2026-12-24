"""scripts/keep_awake.py：晚上準時按每日更新（不靠 GitHub 的排程）。不連網。"""

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("keep_awake", ROOT / "scripts" / "keep_awake.py")
k = importlib.util.module_from_spec(spec)
spec.loader.exec_module(k)


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=k.TAIPEI)


class FakeGitHub:
    """按下去的當成馬上開始；runs 是先前已經有的 (workflow, 時間)。"""

    def __init__(self, clock, runs=(), fail=0):
        self.clock, self.runs, self.pressed, self.fail = clock, list(runs), [], fail

    def ran_since(self, wf, t):
        if self.fail:
            self.fail -= 1
            raise OSError("API 逾時")
        return any(w == wf and x >= t for w, x in self.runs)

    def dispatch(self, wf, inputs):
        now = self.clock()
        self.runs.append((wf, now))
        self.pressed.append((f"{now.astimezone(k.TAIPEI):%H:%M}", wf, inputs))


def simulate(start, runs=(), fail=0):
    """從 start 跑到這一棒結束，不真的等。"""
    t = {"now": at(start)}
    gh = FakeGitHub(lambda: t["now"], runs, fail)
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


def test_late_start_catches_up_once():
    """12/24 那天 20:57 才輪到：只補按一次每日更新，保險流程下一輪再看。"""
    gh, _, end = simulate("2026-12-24T20:57:00")
    first = gh.pressed[:3]
    assert [(a, b) for a, b, _ in first] == [("20:57", k.DAILY), ("21:07", k.GUARD), ("21:37", k.DAILY)]
    assert gh.pressed[-1] == ("23:47", k.GUARD, {"final": "true"})
    assert end >= at("2026-12-25T00:30:00")


def test_does_not_press_twice():
    ran = [(w, at("2026-12-28T23:41:00")) for w in (k.DAILY, k.GUARD, k.DASHBOARD)]
    gh, _, _ = simulate("2026-12-28T23:45:00", ran)
    assert gh.pressed == []


def test_weekend_and_night():
    assert simulate("2026-12-26T18:00:00")[0].pressed in ([], [("23:30", k.SELF, {})])  # 週六只叫醒後端
    gh, pings, _ = simulate("2026-12-28T03:00:00")  # 排程晚到半夜：馬上結束
    assert gh.pressed == [] and pings == []
    assert k.due(at("2026-12-26T00:10:00"))  # 週五過了午夜還算週五
    assert not k.due(at("2026-12-28T00:10:00"))  # 週日過了午夜


def test_hands_over_before_six_hours():
    gh, _, end = simulate("2026-12-28T08:00:00")
    assert gh.pressed == [("13:30", k.SELF, {})]
    assert end - at("2026-12-28T08:00:00") < timedelta(hours=5, minutes=58)


def test_handover_retries():
    t = {"now": at("2026-12-28T08:00:00")}

    class Flaky(FakeGitHub):
        def dispatch(self, wf, inputs):
            if not self.fail:
                return super().dispatch(wf, inputs)
            self.fail -= 1
            raise OSError("API 逾時")
    gh = Flaky(lambda: t["now"], fail=1)
    k.main(gh, clock=lambda: t["now"], sleep=lambda s: t.update(now=t["now"] + timedelta(seconds=s)), ping=lambda: "200")
    assert gh.pressed == [("13:40", k.SELF, {})]


def test_api_error_retries_next_tick():
    gh, _, _ = simulate("2026-12-28T18:30:00", fail=1)
    assert gh.pressed[0][:2] == ("18:40", k.DAILY)


def test_slots_match_workflow_schedules():
    """時間和各 workflow 的排程一致；按的 input 也真的存在。"""
    for h, m, wf, inputs in k.SLOTS:
        text = (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8")
        assert f'cron: "{m} {h - 8} * * 1-5"' in text, (h, m, wf)
        for name in inputs:
            assert f"      {name}:\n" in text
    text = (ROOT / ".github" / "workflows" / k.SELF).read_text(encoding="utf-8")
    assert "actions: write" in text and "workflow_dispatch:" in text
