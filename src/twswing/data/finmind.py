"""FinMind API 用戶端：控制每小時請求數，遇到暫時性錯誤自動退避重試。

免費註冊會員上限為每小時 600 次。FinMind 偶爾會在未達上限時回傳 402，
稍等再試就會成功，所以 402 一律當作暫時性錯誤處理。
"""

from __future__ import annotations

import time
from collections import deque
from typing import Callable

import pandas as pd
import requests

API_URL = "https://api.finmindtrade.com/api/v4/data"

# 402 的等待秒數：先短後長，總計約 2 小時，足以撐過額度重置。
BACKOFF_402 = (10, 30, 60, 120, 300, 600) + (900,) * 6
BACKOFF_TRANSIENT = (5, 15, 30, 60, 120)
# 每天更新用：只是備援，等不起兩小時（12/22 有一次在 402 空等將近一小時被取消，新鮮度也沒存）。總共約 3 分半
BACKOFF_402_DAILY = (10, 30, 60, 120)


class FinMindError(RuntimeError):
    pass


class FinMindPermissionError(FinMindError):
    """資料集需要付費方案。"""


class FinMindClient:
    def __init__(
        self,
        token: str | None,
        max_per_hour: int = 580,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        backoff_402: tuple[float, ...] = BACKOFF_402,
        log: Callable[[str], None] | None = None,
    ):
        self.token = token
        self.backoff_402 = tuple(backoff_402)
        self.max_per_hour = max_per_hour
        self.session = session or requests.Session()
        self.sleep = sleep
        self.clock = clock
        self.log = log or (lambda text: print(text, flush=True))
        self._sent: deque[float] = deque()

    def fetch(
        self,
        dataset: str,
        data_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        params = {"dataset": dataset}
        if data_id:
            params["data_id"] = data_id
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}

        backoff_402 = iter(self.backoff_402)
        backoff_transient = iter(BACKOFF_TRANSIENT)
        while True:
            self._wait_for_quota()
            self._sent.append(self.clock())
            try:
                resp = self.session.get(API_URL, params=params, headers=headers, timeout=120)
            except requests.RequestException as exc:
                self._retry_or_raise(backoff_transient, f"{dataset}/{data_id}: {exc}")
                continue

            if resp.status_code == 200:
                return pd.DataFrame(resp.json().get("data") or [])
            if resp.status_code == 402:
                self._retry_or_raise(backoff_402, f"{dataset}/{data_id}: 402 超過請求上限")
                continue
            if resp.status_code == 400 and "level" in resp.text:
                raise FinMindPermissionError(f"{dataset} 需要付費方案：{resp.text[:200]}")
            if resp.status_code >= 500:
                self._retry_or_raise(backoff_transient, f"{dataset}/{data_id}: HTTP {resp.status_code}")
                continue
            raise FinMindError(f"{dataset}/{data_id}: HTTP {resp.status_code} {resp.text[:200]}")

    def count_recent(self, ages: list[float]) -> None:
        """把上一次執行剛發過的請求（幾秒以前）也算進這一小時，馬上接著跑才不會超過上限。"""
        now = self.clock()
        self._sent = deque(sorted([*self._sent, *(now - a for a in ages)]))

    def _wait_for_quota(self) -> None:
        now = self.clock()
        while self._sent and now - self._sent[0] >= 3600:
            self._sent.popleft()
        if len(self._sent) >= self.max_per_hour:
            wait = 3600 - (now - self._sent[0]) + 1
            self.log(f"  已達每小時 {self.max_per_hour} 次，等待 {wait / 60:.1f} 分鐘")
            self.sleep(wait)

    def _retry_or_raise(self, delays, message: str) -> None:
        delay = next(delays, None)
        if delay is None:
            raise FinMindError(f"重試後仍失敗：{message}")
        self.log(f"  {message}，{delay} 秒後重試")
        self.sleep(delay)
