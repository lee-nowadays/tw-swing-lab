"""常駐工作（keep-awake workflow 跑的）：白天讓後端保持醒著，晚上準時按每日更新。

GitHub 的排程常常晚 5～9 小時才開始（2026-12-18～24 每一次都是），但用 API 按的（workflow_dispatch）馬上就跑。
這個工作白天就在跑，晚上時間到了由它去按，不用等 GitHub 的排程。原本的排程都留著當備援。

- 08:00～23:00 每 10 分鐘叫一次後端 /api/health（Render 免費方案閒置 15 分鐘會睡）。
- 美股更新的排程是清晨 06:30，這時候還沒上工：08:00 一開始就看，GitHub 還沒跑才按（週二到週六）。
- 平日 18:30 起照 SLOTS 按：那個時間以後已經有人（或排程）跑過就不按。晚開始也沒關係，會補按最近的一次。
- GitHub 會在公開 repo 60 天沒有新的 commit 時停掉所有排程：每 10 分鐘看一次，被它停掉的就打開；自己手動停用的不動。
- GitHub 一個工作最多 6 小時：快到時間就自己接下一棒，不用等下一段排程。00:30 結束；半夜才開始的等到 08:00。

只用標準函式庫；GH_TOKEN 是 workflow 自己的 github.token，不需要另外的密鑰。
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

TAIPEI = timezone(timedelta(hours=8))
HEALTH_URL = "https://tw-swing-lab-api.onrender.com/api/health"
TICK = 600
RECHECK = timedelta(minutes=25)  # 按下去之後隔多久再確認有沒有真的跑（排隊時被擠掉就再按）
MAX_PRESS = 2
TIMED_OUT = timedelta(minutes=50)  # 每日更新的上限是 60 分鐘
MAX_RUN = timedelta(hours=5, minutes=30)
OPEN, PING_UNTIL, CLOSE = timedelta(hours=8), timedelta(hours=23), timedelta(hours=24, minutes=30)  # 從那天 00:00 算

DAILY, GUARD, DASHBOARD, SELF = "daily.yml", "daily-guard.yml", "dashboard.yml", "keep-awake.yml"
US_DAILY = "us-daily.yml"
OVERNIGHT = "overnight.yml"  # 隔日沖紙上記錄：要等每日更新跑完
OVERNIGHT_AI = "overnight-ai.yml"  # 隔日沖 AI 版：中午決定，13:25 以前要存好
FORWARD, FORWARD_US = "forward.yml", "forward-us.yml"  # 前瞻檢查：台股晚上暫算，美股早上算
WEEKDAYS = {US_DAILY: range(1, 6), FORWARD_US: range(1, 6)}  # 美股收盤是台北隔天清晨：週二到週六；其他都是週一到週五
SLOTS = [  # (時, 分, workflow, inputs)；和各 workflow 自己的排程同樣的時間
    (6, 30, US_DAILY, {}),
    (7, 10, FORWARD_US, {"last": "false"}),
    (10, 40, FORWARD_US, {"last": "true"}),
    (8, 10, OVERNIGHT, {}),  # 昨天的還沒記到的最後機會（09:00 前要存好）
    (12, 50, OVERNIGHT_AI, {}),
    (13, 5, OVERNIGHT_AI, {}),  # 前一次沒成功才會再做，成功了馬上結束
    (18, 30, DAILY, {"force": "false"}),
    (19, 30, DAILY, {"force": "false"}),
    (19, 50, OVERNIGHT, {}),
    (20, 10, GUARD, {"final": "false"}),
    (20, 20, FORWARD, {"last": "false"}),
    (21, 10, OVERNIGHT, {}),
    (21, 30, DAILY, {"force": "false"}),
    (22, 10, GUARD, {"final": "false"}),
    (22, 20, OVERNIGHT, {}),
    (22, 40, DASHBOARD, {}),  # 融資融券、借券晚上才公布
    (23, 20, FORWARD, {"last": "true"}),
    (23, 40, GUARD, {"final": "true"}),
    (24, 10, OVERNIGHT, {}),  # 23:40 才補好的那天
]

MORNING = timedelta(hours=9)  # 08:10 那次過了 09:00 就沒用了，不補按
NOON = timedelta(hours=13, minutes=20)  # AI 版過了 13:20 才開始就來不及，不補按


def day_start(now: datetime) -> datetime:
    """現在算哪一天的（台北 00:00）：過了午夜到 00:30 還算前一天。"""
    t = now.astimezone(TAIPEI)
    d = t.replace(hour=0, minute=0, second=0, microsecond=0)
    return d - timedelta(days=1) if t - d < CLOSE - timedelta(days=1) else d


def working(now: datetime) -> bool:
    return OPEN <= now - day_start(now) < CLOSE


def due(now: datetime) -> list[tuple[datetime, str, dict]]:
    """每個 workflow 最近一個已經到的時間（WEEKDAYS 那幾天才有）。休市日照按：每日更新和保險流程自己會看休市日、馬上結束。"""
    start = day_start(now)
    last: dict[str, tuple[datetime, str, dict]] = {}
    for h, m, wf, inputs in SLOTS:
        at = start + timedelta(hours=h, minutes=m)
        if wf == OVERNIGHT and h == 8 and now >= start + MORNING:
            continue
        if wf == OVERNIGHT_AI and now >= start + NOON:
            continue
        if at <= now and start.weekday() in WEEKDAYS.get(wf, range(5)):
            last[wf] = (at, wf, inputs)
    return sorted(last.values(), key=lambda x: x[0])


class GitHub:
    def __init__(self, repo: str, token: str):
        self.base, self.token = f"https://api.github.com/repos/{repo}/actions/workflows", token

    def _call(self, path: str, body: dict | None = None, method: str | None = None):
        req = urllib.request.Request(f"{self.base}/{path}".rstrip("/"),
                                     method=method or ("POST" if body is not None else "GET"),
                                     data=None if body is None else json.dumps(body).encode(), headers={
                                         "authorization": f"Bearer {self.token}", "accept": "application/vnd.github+json",
                                         "x-github-api-version": "2022-11-28", "user-agent": "tw-swing-lab"})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
        return json.loads(raw) if raw else {}

    def _runs(self, workflow: str, query: str) -> list[dict]:
        return self._call(f"{workflow}/runs?branch=main&per_page=20&{query}").get("workflow_runs") or []

    def ran_since(self, workflow: str, at: datetime) -> bool:
        """at 以後有沒有在 main 上跑過（排隊中、跑完、失敗都算；沒跑就被取消的不算）。

        跑到 60 分鐘上限被停掉的，GitHub 也寫 cancelled（12/22 有兩次）：跑很久才停的算跑過，不要一直重按。
        保險流程只算用按的：晚到的排程可能是前面那幾次檢查，不能當成最後一次（會推播的那次）。前瞻檢查也一樣（最後一次沒算到要變紅）。"""
        event = "&event=workflow_dispatch" if workflow in (GUARD, FORWARD, FORWARD_US) else ""
        q = f"created=%3E%3D{at.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}{event}"
        return any(r.get("conclusion") != "cancelled" or lasted(r) >= TIMED_OUT for r in self._runs(workflow, q))

    def active(self, workflow: str) -> bool:
        """現在有沒有在跑或排隊。"""
        return any(r.get("status") != "completed" for r in self._runs(workflow, ""))

    def dispatch(self, workflow: str, inputs: dict) -> None:
        self._call(f"{workflow}/dispatches", {"ref": "main", "inputs": inputs})

    def inactive(self) -> list[tuple[int, str]]:
        """repo 60 天沒動靜、被 GitHub 自己停掉的 workflow：[(id, 檔名), …]。自己手動停用的（disabled_manually）不算。"""
        return [(w["id"], w["path"].rsplit("/", 1)[-1]) for w in self._call("").get("workflows") or []
                if w.get("state") == "disabled_inactivity"]

    def enable(self, workflow_id: int) -> None:
        self._call(f"{workflow_id}/enable", method="PUT")


def lasted(run: dict) -> timedelta:
    try:
        a, b = (datetime.fromisoformat(run[x].replace("Z", "+00:00")) for x in ("run_started_at", "updated_at"))
        return b - a
    except (KeyError, AttributeError, ValueError):
        return timedelta(0)


def tick(gh, now: datetime, pressed: dict) -> list[str]:
    """看一次：該按的按下去，回傳按了哪些。pressed：{(時間, workflow): [按下去的時間, …]}。

    剛按的等 RECHECK 再確認有沒有真的跑，沒跑（排隊時被擠掉）再按，同一個時間最多按 MAX_PRESS 次。
    隔日沖、前瞻檢查和保險流程排最後：每日更新還沒確定跑過、或還在跑時先等著，不然它會看到「還沒更新」，最後那次還會推播；
    按了 MAX_PRESS 次都沒跑成就不等了，讓它去說。任何錯誤只印出來、下一輪再試，不能讓整晚的鬧鐘停掉。"""
    out, daily_open = [], False
    for at, wf, inputs in sorted(due(now), key=lambda x: (x[1] == GUARD, x[1] in (OVERNIGHT, FORWARD))):
        if wf in (GUARD, OVERNIGHT, FORWARD) and daily_open:
            continue
        times = pressed.setdefault((at, wf), [])
        try:
            if gh.ran_since(wf, at):
                continue
            waiting = bool(times) and now - times[-1] < RECHECK
            if waiting or len(times) >= MAX_PRESS:
                daily_open |= wf == DAILY and waiting
                continue
            if wf in (GUARD, OVERNIGHT, FORWARD) and gh.active(DAILY):
                continue
            daily_open |= wf == DAILY
            gh.dispatch(wf, inputs)
            times.append(now)
            out.append(wf)
        except Exception as err:  # noqa: BLE001
            print(f"{wf}：{err}，下一輪再試", flush=True)
            daily_open |= wf == DAILY
    return out


def wake_workflows(gh) -> list[str]:
    """把 GitHub 因為 60 天沒動靜停掉的排程打開（停掉的用 API 也按不動，包括下一棒的自己）。自己手動停用的不動。
    任何錯誤只印出來、下一輪再試。"""
    out = []
    try:
        for wid, name in gh.inactive():
            gh.enable(wid)
            out.append(name)
    except Exception as err:  # noqa: BLE001
        print(f"檢查有沒有被停用的排程：{err}，下一輪再試", flush=True)
    return out


def ping() -> str:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=90) as r:
            return str(r.status)
    except urllib.error.HTTPError as err:
        return str(err.code)
    except Exception as err:  # noqa: BLE001
        return f"沒回應（{err}）"


def main(gh=None, clock=lambda: datetime.now(timezone.utc), sleep=time.sleep, ping=ping) -> int:
    gh = gh or GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"])
    began, pressed, worked = clock(), {}, False
    while True:
        now = clock()
        on = working(now)
        if worked and not on:
            print("今天結束", flush=True)
            return 0
        woke = wake_workflows(gh)
        if woke:
            print(f"被 GitHub 停掉的排程打開了：{'、'.join(woke)}", flush=True)
        if now - began >= MAX_RUN:
            try:
                gh.dispatch(SELF, {})  # 接下一棒；同一個 concurrency group，新的開始時會取消這個
                print("快滿 6 小時，已交給下一棒", flush=True)
                return 0
            except Exception as err:  # noqa: BLE001
                print(f"交給下一棒沒成功：{err}，下一輪再試", flush=True)
        line = f"{now.astimezone(TAIPEI):%H:%M}"
        if not on:
            line += " 等到 08:00"  # 排程晚到半夜才開始：不叫醒後端，等早上接著做，當天就不用靠下一段排程
        else:
            worked = True
            if now - day_start(now) < PING_UNTIL:
                line += f" 後端 {ping()}"
            fired = tick(gh, now, pressed)
            line += f" 按了 {'、'.join(fired)}" if fired else ""
        print(line, flush=True)
        sleep(TICK)


if __name__ == "__main__":
    sys.exit(main())
