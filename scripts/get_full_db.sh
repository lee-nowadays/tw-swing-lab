#!/usr/bin/env bash
# 下載「下載資料」workflow 最新一次的完整資料庫（Artifact twswing-sqlite-encrypted，7z 加密）到 data/twswing.sqlite。
# repo 是公開的，FinMind 的資料不得轉散布，所以 Artifact 一律加密（repo secret DB_ZIP_PASSWORD）。
# 只拿這個 repo 的 main 做出來的那份。
# 找不到或沒有密碼就回傳 1（呼叫的 workflow 會改用快取）。需要環境變數 GH_TOKEN、GITHUB_REPOSITORY、DB_ZIP_PASSWORD。
set -euo pipefail
if [ -z "${DB_ZIP_PASSWORD:-}" ]; then echo "沒有 DB_ZIP_PASSWORD，不下載完整資料庫"; exit 1; fi
run_id=$(gh api "repos/$GITHUB_REPOSITORY/actions/artifacts?name=twswing-sqlite-encrypted&per_page=100" \
  --jq '[.artifacts[] | select(.expired == false and .workflow_run.head_branch == "main" and .workflow_run.head_repository_id == .workflow_run.repository_id)][0].workflow_run.id // empty')
if [ -z "$run_id" ]; then
  echo "找不到完整資料庫：請先跑 Actions →「下載資料」。"
  exit 1
fi
mkdir -p data
gh run download "$run_id" --repo "$GITHUB_REPOSITORY" -n twswing-sqlite-encrypted -D data
command -v 7z >/dev/null || sudo apt-get install -y -qq p7zip-full
7z x -y "-p$DB_ZIP_PASSWORD" -odata data/twswing.sqlite.7z > /dev/null
rm data/twswing.sqlite.7z
[ -f data/twswing.sqlite ] || { echo "解壓縮後找不到 data/twswing.sqlite"; exit 1; }
echo "完整資料庫來自執行 $run_id：$(du -h data/twswing.sqlite | cut -f1)"
