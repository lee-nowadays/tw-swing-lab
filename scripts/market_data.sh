#!/usr/bin/env bash
# data/market 的行情檔（加權、0050、00631L、美股日K；有一部分來自 FinMind，不能公開散布）在 repo 裡只放加密版 *.csv.enc。
#   bash scripts/market_data.sh open   # 解開成 data/market/*.csv（GitHub 上跑測試、回測、每日更新前用）
#   bash scripts/market_data.sh seal   # 把 data/market/*.csv 加密成 *.csv.enc（更新完行情檔、要存回 repo 前用）
# 金鑰：環境變數 MARKET_KEY（workflow 裡是 repo secret DB_ZIP_PASSWORD；12/23 起不再用 FinMind token，換 token 也解得開）。解開的 *.csv 在 .gitignore，不會被 commit。
# 解開後內容和加密前一字不差，所以已登記研究裡核對的檔案 sha256 不受影響。
set -euo pipefail
cd "$(dirname "$0")/../data/market"
FILES=(prices corporate_actions us_prices)
if [ -z "${MARKET_KEY:-}" ]; then
  if [ "${1:-open}" = open ] && ! ls ./*.csv.enc >/dev/null 2>&1; then exit 0; fi
  echo "沒有 MARKET_KEY，沒辦法${1:-open}行情檔"; exit 1
fi
case "${1:-open}" in
  open)
    for f in "${FILES[@]}"; do
      if [ ! -f "$f.csv.enc" ] && [ -f "$f.csv" ]; then continue; fi  # 還沒加密的舊版 repo
      openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in "$f.csv.enc" -out "$f.csv" -pass env:MARKET_KEY
    done
    echo "行情檔已解開：$(ls -1 ./*.csv | tr '\n' ' ')" ;;
  seal)
    for f in "${FILES[@]}"; do
      openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -in "$f.csv" -out "$f.csv.enc" -pass env:MARKET_KEY
    done
    echo "行情檔已加密" ;;
  *) echo "用法：market_data.sh open|seal"; exit 2 ;;
esac
