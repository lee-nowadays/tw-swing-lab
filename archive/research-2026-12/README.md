# 已封存的事前登記研究（第 3～6 輪，2026-12）

12/23 使用者要專案「乾淨一點、少包袱」，把只為這幾輪研究存在的程式和測試拿掉，只留下登記檔、結果檔和說明。
網站、每日更新、模擬帳戶都沒用到這些程式，封存不影響它們。

## 這裡有什麼

- `config/`：各輪的事前登記檔（先寫好要測什麼、怎樣算過，才看結果）。
- `results/`：各輪跑出來的結果檔，和當時的 `.sha256`。
- `docs/`：各輪的登記說明、引擎修正紀錄。

研究程式（`src/twswing/research/r3*.py`、`r4_*.py`、`r5_*.py`、`staging.py`、`scripts/r6_*.py`）
和只核對這幾輪的測試，都已從 main 拿掉（`scripts/r6_registration.py`、`r6_closure_probe.py` 12/25 為了正式登記又放回來）；要看原始碼，到 git 歷史裡封存這個 commit 的前一個 commit 找。

## 各輪在測什麼

| 輪 | 檔名開頭 | 內容 |
|---|---|---|
| 3 | `r3` | 新策略 S1～S3 的事前登記回測 |
| 3 | `r3_s4` | S4 營收策略。12/23 結果：沒過（樣本內前半年化 1.6%，0050 9.0%；夏普 0.77 < 1.14） |
| 4 | `r4_h1`、`r4_risk` | 帳戶風險規則（跌深熔斷、半額）的歷史壓力測試，定出 `config/account_policy.json` |
| 4 | `r4_u1` | 美股輪動（結果 `results/r4_u1.json`，原本只在 research-r4-us-result 分支） |
| 5 | `r5_b`、`r5_recheck`、`r5_engine_fixes` | 帳戶規則的歷史演練，和引擎修正後的重驗 |
| 6 | （`docs/r6/` 仍在原處；程式審查往返在 `docs/r6-review/`） | 前瞻檢查的登記規格；規則留在 `forward.py`、`config/forward_windows.json`，網站「前瞻」頁照用 |
| — | `staging` | 分批進場、小本金試算 |

第三輪移除的法人型態，12/23 重驗仍不通過（樣本內夏普 0.828 < 0050 的 0.978），結果在 `results/recheck_institutional.json`；S4 的結果在 `results/r3_s4.json`（兩份原本只在 research-r3-s4 分支）。

## commit 編號

12/23 改寫過 git 歷史（拿掉舊行情檔的明碼），之後所有 commit 編號都換了。
登記檔、結果檔、說明裡寫的是改寫前的編號，對照表在 `commit-map.tsv`（左：改寫前，右：改寫後）。
