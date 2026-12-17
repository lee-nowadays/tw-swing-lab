#!/usr/bin/env bash
# 下載「下載資料」workflow 最新一次抓完的完整資料庫（Artifact twswing-sqlite）到 data/twswing.sqlite。
# 找不到就回傳 1（例如還沒抓完過，或超過 90 天被刪了）。需要環境變數 GH_TOKEN、GITHUB_REPOSITORY。
set -euo pipefail
run_id=$(gh api "repos/$GITHUB_REPOSITORY/actions/artifacts?name=twswing-sqlite&per_page=20" \
  --jq '[.artifacts[] | select(.expired == false)][0].workflow_run.id // empty')
if [ -z "$run_id" ]; then
  echo "找不到完整資料庫：請先把 Actions →「下載資料」跑到出現「下載完成」。"
  exit 1
fi
mkdir -p data
gh run download "$run_id" --repo "$GITHUB_REPOSITORY" -n twswing-sqlite -D data
(cd data && unzip -o -q twswing.sqlite.zip && rm twswing.sqlite.zip)
echo "完整資料庫來自執行 $run_id：$(du -h data/twswing.sqlite | cut -f1)"
