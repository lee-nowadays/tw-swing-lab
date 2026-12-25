"""太久沒動靜被 GitHub 停掉的排程，常駐工作要打開；自己手動停用的不能動。不連網。"""

from datetime import timedelta

import pytest

from test_keep_awake import at, k

STATES = {"daily.yml": "disabled_inactivity", "keep-awake.yml": "disabled_inactivity", "us-daily.yml": "active",
          "dashboard.yml": "disabled_manually"}


class Api(k.GitHub):
    def __init__(self, states, fail=False):
        super().__init__("o/r", "t")
        self.states, self.fail, self.enabled = dict(states), fail, []

    def _call(self, path, body=None, method=None):
        if self.fail and (path == "" or method == "PUT"):
            raise OSError("連不上")
        if path == "":
            return {"workflows": [{"id": i, "path": f".github/workflows/{n}", "state": s}
                                  for i, (n, s) in enumerate(self.states.items())]}
        if method == "PUT":
            i, _, what = path.partition("/")
            assert what == "enable" and body is None
            name = list(self.states)[int(i)]
            self.enabled.append(name)
            self.states[name] = "active"
        return {}


def run(gh, start, hours):
    t = {"now": at(start)}

    class Done(Exception):
        pass

    def sleep(s):
        t["now"] += timedelta(seconds=s)
        if t["now"] >= at(start) + timedelta(hours=hours):
            raise Done
    with pytest.raises(Done):
        k.main(gh, clock=lambda: t["now"], sleep=sleep, ping=lambda: "200")


def test_only_inactive_ones_are_switched_on(capsys):
    gh = Api(STATES)
    run(gh, "2026-12-28T09:00:00", 1)
    assert gh.enabled == ["daily.yml", "keep-awake.yml"]  # 打開一次就好
    assert gh.states["dashboard.yml"] == "disabled_manually"
    assert "daily.yml" in capsys.readouterr().out


def test_stopped_in_the_middle_of_a_run():
    gh = Api({"daily.yml": "active"})
    t = {"n": 0}

    def ping():
        t["n"] += 1
        if t["n"] == 3:
            gh.states["daily.yml"] = "disabled_inactivity"
        return "200"
    now = {"t": at("2026-12-28T09:00:00")}

    def sleep(s):
        now["t"] += timedelta(seconds=s)
        if t["n"] >= 5:
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        k.main(gh, clock=lambda: now["t"], sleep=sleep, ping=ping)
    assert gh.enabled == ["daily.yml"]


def test_errors_do_not_stop_the_alarm():
    gh = Api(STATES, fail=True)
    run(gh, "2026-12-28T09:00:00", 1)
    assert gh.enabled == []


def test_request_shape(monkeypatch):
    """真的送出去的網址和方法（列清單不能帶結尾斜線，打開要用 PUT）。"""
    seen = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"workflows": [{"id": 7, "path": ".github/workflows/daily.yml", "state": "disabled_inactivity"}]}' \
                if len(seen) == 1 else b""
    monkeypatch.setattr(k.urllib.request, "urlopen", lambda req, timeout: seen.append((req.method, req.full_url)) or Reply())
    assert k.wake_workflows(k.GitHub("o/r", "t")) == ["daily.yml"]
    base = "https://api.github.com/repos/o/r/actions/workflows"
    assert seen == [("GET", base), ("PUT", f"{base}/7/enable")]
