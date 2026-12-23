# 第六輪：程式第 3 次審查（最終複審）— 分析師 A

對象：wt-r6 分支 r6-forward 3a6668b（對 7f77ef0 的 diff）。對照 A-codereview2、T-coderesponse2、spec-v3-addendum 末節。
做法：讀 diff；/tmp/a6s/r3/ 探測腳本（只讀 wt-r6）；改壞在 /tmp/r6mut5（本機 clone 3a6668b，已還原）；revert 探測在另一個 clone /tmp/r6rev。wt-r6 沒改。
測試：`PYTHONPATH=src python -m pytest tests -q --continue-on-collection-errors` → 585 passed、5 errors（缺 sqlalchemy／fastapi），和交易員相同；/tmp/r6mut5 三個 r6 測試檔 273 passed。

---

## 一、新引入的嚴重

**S5　C11 的「已解決」走不到 → etf 退回後恢復欄只要窗內有一筆錯誤事件就永遠不過 → 建議移除。**
新函式 `c11_unresolved_events` 把「被後來事件 `supersedes`」當成已解決；但 `new_events` 只在**同鍵（同實驗、同 kind、同日）內容變了**時產生 supersedes，更正後那筆仍是同一種錯誤事件、仍在窗內 → 仍算未解決。事件檔沒有任何「解決」的寫法。
探測（/tmp/a6s/r3/c11_probe.py）：etf 窗內一筆 `data_revised`，再用 `new_events` 寫一筆更正（values 加「追查是 FinMind 補除權息，R 無誤」）→ `c11_unresolved_events` 仍回傳更正那筆。
後果：C11 在恢復欄是「要過」。`data_revised` 是規格第 3 節月結 `ledger_sha` 重算變了就記的常態紀錄（已有「翻盤取較嚴」處理），除權息晚到、FinMind 補資料都會觸發；6 個月窗內幾乎一定有 → 恢復欄 fail → removed，原因不是策略。另外 `reconcile_mismatch` 列進錯誤種類違反 spec-v3 2.2「對不上只產生作業事件，只有追查出是 R 本身錯才影響 E9」和 D10（對帳差異是晉升前置條件，不是 E9）；M2 已說網站跑未修正引擎的差異不得排除，等於修正版上線前的差異會直接把 etf 判掉。`c11` 在登記檔、登記後屬「不准改」，必須登記前修。
改：(1) `error_kinds` 拿掉 `reconcile_mismatch`（追查是 R 錯的走 3.3 R 程式錯／M3）；`data_revised` 改由「兩版判定取較嚴」處理，不進 C11，或只算「判定翻盤且未重判」的。(2) 事前寫死「解決」：新增事件種類（例如 `error_resolved`，supersedes 原 event_id，values 記原因和證據），只准程式依條件產生——`data_gap`：那天的 R 淨值已補齊、C1 不缺；`missing_action_suspect`：除權息表已有該 action，或兩個來源都確認沒有；不准手動標解決。(3) 測試：同鍵更正後仍未解決、`error_resolved` 才解決、`reconcile_mismatch` 不影響 C11。

---

## 二、複審 A-codereview2

| 項 | 結果 |
|---|---|
| S3 零股標錯 | **修好**。`board_odd` 照 `Costs.real_odd` 換實際股數拆整張／零股；`exec_check` 混合單整張部分進 n、零股另報；整數 `odd_lot` 被拒。重跑本機 2024-01-02～2026-12-16「全部跟規則」帳戶（/tmp/a6s/r3/etf_fills3.py）：11 筆全是混合單（例 0050 分割後 31,958＝31,000＋958），C4 → n＝11、n_v＝11、pass。 |
| S4 回呼繞過 | **修好**。`bypass.py` 的回呼 → ReplayError；設定、修正、歷史長度由重放器從登記檔決定，每天 `_ctx_ok` 核；帳本 meta 記 engine_fixes、window_days；美股 meta 也記快照 sha。殘留見中 M-k（既有、非新引入）。 |
| M-h e9_verdict 信任輸入 | **大部分修好**：window、days_since_end、p10（核 dist_sha）、C9（自己呼叫 e10_check）、C10、C11、C2 都改成自己算、給的只核對。殘留見中 M-l。C11 的算法本身見 S5。 |
| M-i 基底檢查 | **修好**。revert 探測（/tmp/r6rev）：把 paper.py 修正行改回 → 拒絕；三份鎖 sha 核 commit 裡的檔；seal 擋 null 欄位與 dist/oc/ref sha 非 null；REQUIRED_BASE 有測試。限制見輕 L-e。 |
| M-j 快照取 T0 commit | **修好**。從 1ae71d3（12-19 00:44 台北）git show、AST 讀移除清單；草稿記來源與比對（只差 meta.backtest_at、快照相同）。 |

判斷點條件：DTB3 上限 5 交易日＋整條空報錯（`rf_lookup`，取 < d，沒偷看）✓；E4／site 成本寫進 `costs_report_only` ✓；deviations 補 4 條 ✓；恢復欄白話加「0050 留到 1 月檢討」✓；2.1 補句 ✓。

---

## 三、繞過探測（/tmp/a6s/r3/bypass3.py）

| 探測 | 結果 |
|---|---|
| 傳舊回呼 | ReplayError ✓ |
| days 插週六 | ReplayError（`_ctx_ok` 資料範圍）✓ |
| 登記 tw_window_days 改 300 | 帳本變（確認從登記讀）✓ |
| days 少一個交易日 | **照跑、帳本變**（M-k） |
| 日K只給 T0 前 40 天（不足 600 天） | **照跑、帳本變**（M-k） |
| e9_verdict：兩版帳本淨值砍半、判定用的 nav／fills 不變 | **pass、C2＝same**（M-l，/tmp/a6s/r3/bind_probe.py） |

---

## 四、改壞（/tmp/r6mut5；工具 /tmp/a6s/mut3/，結果 result_a.txt、result_b.txt）

共 50 處（上次 31 處去掉已不存在的 C4、C6，錨點改到新程式，加 A10b 和我對新程式做的 20 處 N1～N20）：**41 抓到、9 沒抓到**。
- 上次沒抓到的 9 處：A2、A4、A10、B4、B11、B12、C2 **現在都抓到**；A1、B13 仍沒抓到（上次已判近等價，維持）。
- 新程式沒抓到 7 處（都是測試缺口，現行程式行為正確）：

| id | 改壞 | 評 |
|---|---|---|
| N4 | 混合單零股未驗改用整張開盤價判斷 | 輕（只影響零股報告） |
| N6 | C10 不比方向（R 買、網站同日同股賣也算對應） | 中：C10 在恢復欄要過，方向放寬沒測試 |
| N10 | C11 不收 strategy＝"all" 的事件 | 輕 |
| N11 | 拿掉「nav_history 只能到 T0」 | 中：這是擋偷看的防線，沒測試 |
| N13 | 恢復欄收窗內 E10 觸發不拒 | 輕 |
| N15 | 美股 `us_signal_window_days` 不核 | 輕 |
| N17 | `fixes_present` 只比 tests/ 的檔 | 中：真 repo 只 revert src 的情境沒測試（暫存 repo 的測試檔不在 src／tests 下） |

---

## 五、中（不擋簽核，登記前建議補）

- **M-k（既有）R 的交易日、資料長度仍由呼叫端決定**：`days` 少一天、日K不足 `tw_window_days` 都照跑、帳本變，C2 兩版用同一份輸入抓不到（網站對帳才可能抓到）。改：`days` 要等於資料裡 (T0, days[-1]] 的 TAIEX 交易日；日K最早日要 ≤ T0−tw_window_days（容第一個交易日）。
- **M-l（M-h 殘留）判定用的 nav／fills 沒綁到核過 C2 的帳本**：docstring 說「是不是鎖定版由 C2 管」，但 `inputs["nav"]`、`fills`、`r_skipped` 和 `ledgers["locked"]` 沒核對。改：要求它們等於 locked 帳本（或直接從 `ledgers["locked"]` 取），測試附上。
- N6、N11、N17 補測試。

## 六、輕
- L-e　`fixes_present` 是文字比對：在 diff 上下文之外加一行中和（例 paper.py 查完除權息後 `acts = acts.iloc[0:0]`）照樣過（/tmp/r6rev 實測）。登記時另在 r_lock.commit 跑 tests/test_r5_ledger.py 留紀錄即可。
- L-f　美股 `replay` 缺 `us_signal_window_days` 時不核（規格寫「要等於」）；改成必填。
- 上次 L-b、L-c、L-d 照交易員說法 1 月一起做，同意。

---

## 七、addendum 末節逐段

| 段 | 表態 |
|---|---|
| 2.1 ledger_sha 補句（含成交比率欄、股數欄、欄名格式） | **簽** |
| 2.4 整張／零股拆開 | **簽** |
| 2.1／6 R 只收資料 | **簽**；請加一句「`days`＝資料裡 (T0, 最後一天] 的交易日；日K 要涵蓋 T0−`tw_window_days`」（M-k），加了不必再送簽 |
| 2.1 DTB3 上限 | **簽** |
| 4.1 新欄位 | **簽**，**`c11` 一列除外：不簽**（S5；照 S5 改寫錯誤種類和「已解決」定義後再送簽） |
| 4.4 seal | **簽** |
| 4.1 快照來源（M-j） | **簽** |
| 3.3／6 e9_verdict 重算 | **簽**；請加一句「nav、fills、r_skipped 要等於 `ledgers.locked`（核 ledger_sha）」（M-l），加了不必再送簽 |

## 八、簽核前要做
1. S5：改 `c11` 錯誤種類與「已解決」的事前定義、程式、測試；addendum c11 列重寫送簽。
2. （建議）M-k、M-l 與 N6、N11、N17 測試。

簽核：不同意（1 項嚴重）
