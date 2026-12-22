#!/usr/bin/env bash
# 打開下載下來的資料庫 Artifact：新的是加密的 twswing.sqlite.zip.enc（公開 repo，FinMind 資料不能散布），
# 舊的是沒加密的 twswing.sqlite.zip。加密的要環境變數 ART_KEY（repo secret FINMIND_TOKEN）。
set -euo pipefail
cd "$1"
if [ -f twswing.sqlite.zip.enc ]; then
  if [ -z "${ART_KEY:-}" ]; then echo "資料庫是加密的，但沒有 ART_KEY"; exit 1; fi
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in twswing.sqlite.zip.enc -out twswing.sqlite.zip -pass env:ART_KEY
  rm twswing.sqlite.zip.enc
fi
unzip -o -q twswing.sqlite.zip && rm twswing.sqlite.zip
