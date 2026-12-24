"""常駐工作（keep-awake workflow 跑的）：白天讓後端保持醒著，晚上準時按每日更新。

GitHub 的排程常常晚 5～9 小時才開始（2026-12-18～24 每一次都是），但用 API 按的（workflow_dispatch）馬上就跑。
這個工作白天就在跑，晚上時間到了由它去按，不用等 GitHub 的排程。原本的排程都留著當備援。

- 08:00～23:00 每 10 分鐘叫一次後端 /api/health（Render 免費方案閒置 15 分鐘會睡）。
- 平日 18:30 起照 SLOTS 按：那個時間以後已經有人（或排程）跑過就不按。晚開始也沒關係，會補按最近的一次。
- GitHub 一個工作最多 6 小時：快到時間就自己接下一棒，不用等下一段排程。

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
MAX_RUN = timedelta(hours=5, minutes=30)
OPEN, PING_UNTIL, CLOSE = timedelta(hours=8), timedelta(hours=23), timedelta(hours=24, minutes=30)  # 從那天 00:00 算

DAILY, GUARD, DASHBOARD, SELF = "daily.yml", "daily-guard.yml", "dashboard.yml", "keep-awake.yml"
SLOTS = [  # (時, 分, workflow, inputs)；和各 workflow 自己的排程同樣的時間
    (18, 30, DAILY, {"force": "false"}),
    (19, 30, DAILY, {"force": "false"}),
    (20, 10, GUARD, {"final": "false"}),
    (21, 30, DAILY, {"force": "false"}),
    (22, 10, GUARD, {"final": "false"}),
    (22, 40, DASHBOARD, {}),  # 融資融券、借券晚上才公布
    (23, 40, GUARD, {"final": "true"}),
]


def day_start(now: datetime) -> datetime:
    """現在算哪一天的（台北 00:00）：過了午夜到 00:30 還算前一天。"""
    t = now.astimezone(TAIPEI)
    d = t.replace(hour=0, minute=0, second=0, microsecond=0)
    return d - timedelta(days=1) if t - d < CLOSE - timedelta(days=1) else d


def working(now: datetime) -> bool:
    return OPEN <= now - day_start(now) < CLOSE


def due(now: datetime) -> list[tuple[datetime, str, dict]]:
    """每個 workflow 最近一個已經到的時間（平日才有）。休市日照按：每日更新和保險流程自己會看休市日、馬上結束。"""
    start = day_start(now)
    if start.weekday() >= 5:
        return []
    last: dict[str, tuple[datetime, str, dict]] = {}
    for h, m, wf, inputs in SLOTS:
        at = start + timedelta(hours=h, minutes=m)
        if at <= now:
            last[wf] = (at, wf, inputs)
    return sorted(last.values(), key=lambda x: x[0])


class GitHub:
    def __init__(self, repo: str, token: str):
        self.base, self.token = f"https://api.github.com/repos/{repo}/actions/workflows", token

    def _call(self, path: str, body: dict | None = None):
        req = urllib.request.Request(f"{self.base}/{path}", method="POST" if body is not None else "GET",
                                     data=None if body is None else json.dumps(body).encode(), headers={
                                         "authorization": f"Bearer {self.token}", "accept": "application/vnd.github+json",
                                         "x-github-api-version": "2022-11-28", "user-agent": "tw-swing-lab"})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
        return json.loads(raw) if raw else {}

    def ran_since(self, workflow: str, at: datetime) -> bool:
        """at 以後有沒有在 main 上開始過（排隊中、跑完都算；被取消的不算）。"""
        since = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        runs = self._call(f"{workflow}/runs?branch=main&created=%3E%3D{since}&per_page=20").get("workflow_runs") or []
        return any(r.get("conclusion") != "cancelled" for r in runs)

    def dispatch(self, workflow: str, inputs: dict) -> None:
        self._call(f"{workflow}/dispatches", {"ref": "main", "inputs": inputs})


def tick(gh, now: datetime, pressed: set) -> list[str]:
    """看一次：該按的按下去，回傳按了哪些。每日更新剛按下去時，保險流程等下一輪再說
    （不然它會看到「還沒更新」，最後那次還會推播）。GitHub API 出錯只印出來，下一輪再試。"""
    out = []
    for at, wf, inputs in due(now):
        if (at, wf) in pressed or (wf == GUARD and DAILY in out):
            continue
        try:
            if not gh.ran_since(wf, at):
                gh.dispatch(wf, inputs)
                out.append(wf)
            pressed.add((at, wf))
        except (urllib.error.URLError, OSError, ValueError) as err:
            print(f"{wf}：{err}，下一輪再試", flush=True)
    return out


def ping() -> str:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=90) as r:
            return str(r.status)
    except urllib.error.HTTPError as err:
        return str(err.code)
    except (urllib.error.URLError, OSError) as err:
        return f"沒回應（{err}）"


def main(gh=None, clock=lambda: datetime.now(timezone.utc), sleep=time.sleep, ping=ping) -> int:
    gh = gh or GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"])
    began, pressed = clock(), set()
    while working(clock()):
        now = clock()
        if now - began >= MAX_RUN:
            try:
                gh.dispatch(SELF, {})  # 接下一棒；同一個 concurrency group，新的開始時會取消這個
                print("快滿 6 小時，已交給下一棒", flush=True)
                return 0
            except (urllib.error.URLError, OSError, ValueError) as err:
                print(f"交給下一棒沒成功：{err}，下一輪再試", flush=True)
        line = f"{now.astimezone(TAIPEI):%H:%M}"
        if now - day_start(now) < PING_UNTIL:
            line += f" 後端 {ping()}"
        fired = tick(gh, now, pressed)
        print(line + (f" 按了 {'、'.join(fired)}" if fired else ""), flush=True)
        sleep(TICK)
    print("不在 08:00～00:30，結束", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
