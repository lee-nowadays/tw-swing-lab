# 登記之後還要做的（1 月）

**2026-12-28：第 1～7 項接好了**，怎麼跑見最下面「現在怎麼跑」。還沒做的是第 8、9 項，和網站模擬帳戶的對帳（只影響談真錢之前的條件，不影響過不過）。

登記只鎖住規則，**不會讓每天的檢查開始跑**。下面照順序做完之前，網站一律寫「自動檢查還沒接上」，不要先改字。
順序是硬的（spec-v3 4.3）：分布和作業特性沒凍結前，`forward.require_frozen` 會拒絕算任何前瞻結果。

| # | 做什麼 | 要注意 |
|---|---|---|
| 1 | 備齊資料：台股個股、0050、00631L 用每週「下載資料」存的完整資料庫；另外要 QQQ、QLD、DTB3、DEXTAUS | R 的台股價格用那份 FinMind 資料庫，**不要用網站資料庫**：網站的價格先抓證交所，會和 `etf` 的第二來源同源。分布只准用到 2026-12-18，之後的列先截掉 |
| 2 | 算回測分布（3.1，方法 A；新高突破、核心加衛星 12 個月窗，QLD 6 個月窗）和作業特性（3.2）→ `results/r6_forward_dist.json`、`results/r6_forward_oc.json` | 要寫：每個起點跑一次 R 的程式（`forward.fresh_start_windows` 等純函式已經有） |
| 3 | 修訂登記檔：`dist_sha`、`oc_sha`、`r_lock.ref_ledger_sha` 從 null 填一次，加一筆 `amendments`，重算 `r6_reg.sha256`，新的檢查碼給使用者 | 修訂用的指令還沒寫：從上一版登記檔讀舊值，`forward.amendment_ok` 過了才更新 sha（登記腳本的 `seal` 登記後就不准再用）。一筆修訂一個 commit；這時樹裡不能有 `results/forward_status.json`、`forward_events.jsonl` |
| 4 | 寫 `src/twswing/web/forward_io.py`：讀登記檔（核 sha）、組資料、跑 R、呼叫判定、寫 `forward_status.json`、`forward_events.jsonl` | 補 A-codereview5 留到 1 月的：M-p（事件檔依寫入順序 `detected_on` 不可遞減、asof 不收外部參數）、L-g、L-h、L-i、C1 和 `r_fix_pending` 套同一個時間上限 |
| 5 | 第二來源開盤價：台股證交所、櫃買；QLD 用登記檔指名的那家 | 每筆成交日存查詢時間和回應檔；拿不到標「未驗」，不准換別家 |
| 6 | 排一個工作：每個交易日算、每個月底結一次 | 沒跑完要有人知道（比照 `daily-guard.yml`） |
| 7 | 網站：`forwardsite._state` 現在看到 `needs_user` 就一律寫「碰到條件」，過、沒過、無法判定會長得一樣；改成先看退場、再看期滿結果，還在等資料的寫「等資料」 | 測試要用 `forward.status_row` 真的產生的列 |
| 8 | 即時運行起點 L0：照每日更新的執行紀錄定（12/22 恢復，第一次成功是台北 12/23 凌晨） | 只影響談真錢前的條件，不影響過不過 |
| 9 | QLD 的美股模擬帳戶 | 只有 QLD 期滿過了、要談真錢才需要 |

ETF 換檔規則 2026-12-31 那次月底檢查，要等 1～4 做完才算得出來，算出來標「事後補算」。

## 期限

| 什麼 | 最晚 |
|---|---|
| QLD 波動度版判定 | 2027-06-17 收盤；資料缺最多等到 2027-07-19 |
| 新高突破、核心加衛星判定 | 2027-12-17 收盤；資料缺最多再等 20 個交易日 |

## 現在怎麼跑

| 什麼 | 在哪裡 |
|---|---|
| 過去最差那條線、作業特性、參考帳本 | `scripts/r6_freeze.py compute`（算）、`verify`（用 R 原本的程式抽三段重跑，帳本要一字不差）、`amend`（填登記檔，只能一次）。結果 `results/r6_forward_dist.json`、`r6_forward_oc.json` |
| 每天 | `forward.yml`（台股）、`forward-us.yml`（美股），共用 `forward-run.yml`；`scripts/keep_awake.py` 準時按 |
| 判定前的整理 | `src/twswing/forward_check.py`、`forward_inputs.py`（純函式）；讀寫在 `web/forward_io.py` |
| 結果 | `forward-results` 分支：`results/forward_status.json`、`forward_events.jsonl`（只加不改）、`forward_closings.json`（月結）、`forward_runs.json`（哪天算到哪天）；`evidence/` 是加密的帳本、第二家開盤價和回應檔。網站讀資料庫 kv `forward_status` |
| 試跑 | `scripts/r6_rehearse.py`：起點搬到過去、期限也在 2026-12-18 以前，從頭跑到期滿 |

- **台股平日是暫算**：完整資料庫每週日才有，平日用每日更新的價格先算進度；暫算碰到條件不寫事件，週日用完整資料算出來一樣才算數。
- **第一個起點是 2016 年 8 月，不是 2015 年**：R 要起點往前 600 天的日K，資料從 2015-01-05 起。只會讓起點少，沒有用到別的資料。
- **判定程式（forward.py）改過就停**：要先接上新舊兩版都判、取較嚴（spec-v3 2.3），不能直接用新的判。R 用到的檔案改過沒關係，每次都會另外跑鎖定版，不一樣就兩版都判。
- **美股月結晚幾天**：利率（DTB3）晚公布，月底那天的利率出來了才結那個月。
- 零股成交沒有第二家的「盤中零股第一次撮合價」，一律標未驗；台股三個實驗這條只列出來參考。
- 期滿後窗內持有的股票分割過，股數換成分割後再判（`forward_inputs.adjust_splits`），金額不變。
