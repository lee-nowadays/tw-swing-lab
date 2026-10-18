"""GitHub Actions 失敗時推一張 Discord 卡片。只用標準函式庫：安裝套件那一步失敗時也能執行。

    python3 .github/scripts/notify_failure.py "每日訊號"

網址從環境變數 WEBHOOK 讀取；程式自己已經推送過警告時（RUNNER_TEMP/discord-notified 存在），就不再重複通知。
"""

import json
import os
import sys
import urllib.request
from pathlib import Path

name = sys.argv[1]
marker = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "discord-notified"
if marker.exists():
    sys.exit(0)
webhook = os.environ.get("WEBHOOK")
if not webhook:
    sys.exit("沒有設定 webhook，無法通知")
run_url = os.environ.get("RUN_URL", "")
payload = {
    "content": f"⚠️ {name}沒有成功執行",
    "embeds": [{
        "title": f"⚠️ {name}沒有成功執行",
        "description": (f"今天的卡片可能沒有送出或內容不完整。\n可以到 GitHub 的 Actions 看錯誤原因，或按 Run workflow 重跑。\n"
                        f"[查看執行紀錄]({run_url})"),
        "color": 0xFAB219,
    }],
}
req = urllib.request.Request(webhook, data=json.dumps(payload).encode(), method="POST",
                             headers={"Content-Type": "application/json", "User-Agent": "tw-swing-lab"})
urllib.request.urlopen(req, timeout=30)
