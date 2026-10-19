"""備援排程用：這個 workflow 今天（台灣時間）是否已經有一次成功的排程執行。

    python3 .github/scripts/already_ran_today.py <workflow 檔名>              # 印出 true／false
    python3 .github/scripts/already_ran_today.py <workflow 檔名> --manual     # 手動執行成功也算

盤前卡片用：GitHub 的排程常延遲或漏掉，所以一個早上排好幾次；今天已經成功送出就略過後面的，避免重複推送。
加 --manual 時手動執行的成功也算（手動補送過就不再送）。
只用標準函式庫與 runner 內建的 gh。
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

workflow = sys.argv[1]
events = {"schedule", "workflow_dispatch"} if "--manual" in sys.argv[2:] else {"schedule"}
taipei = timezone(timedelta(hours=8))
today = datetime.now(taipei).date()
out = subprocess.run(
    ["gh", "run", "list", "--repo", os.environ["GITHUB_REPOSITORY"], "--workflow", workflow, "--limit", "20",
     "--json", "databaseId,event,conclusion,createdAt"],
    capture_output=True, text=True, check=True,
).stdout
current = int(os.environ.get("GITHUB_RUN_ID", "0"))
done = any(
    r["event"] in events and r["conclusion"] == "success" and r["databaseId"] != current
    and datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00")).astimezone(taipei).date() == today
    for r in json.loads(out)
)
print("true" if done else "false")
