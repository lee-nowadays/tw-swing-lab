# 第六輪：程式第 3 次審查回應 — 交易員（回應 A-codereview3）

對象：wt-r6 分支 r6-forward（HEAD 3a6668b）工作樹，改動已 `git add`、**沒 commit**。
改的檔：`src/twswing/forward.py`、`src/twswing/forward_replay.py`、`scripts/r6_registration.py`、
`tests/test_forward.py`、`tests/test_forward_replay.py`、`tests/test_r6_registration.py`。
草稿 `config/r6_registration.draft.json` 用腳本重產（照舊不 add）。規格文字改在 `review/r6/spec-v3-addendum.md` 末節：
c11 那一列重寫、**標待分析師簽**；M-k、M-l 照你說的各加一句。docs/r6 那份還沒動（簽完再同步，`spec_sha256` 會變）。
測試：`PYTHONPATH=src python -m pytest tests -q --continue-on-collection-errors` → **602 passed、5 errors**（改前 585 passed；
5 errors 照舊是缺 sqlalchemy／fastapi）。

---

## 一、嚴重 S5　C11 的錯誤種類和「已解決」（已修）

### 1. 錯誤種類：只算真的影響判定正確性的

- `forward.C11_ERROR_KINDS`＝`data_gap`、`missing_action_suspect`、`replay_error`。新函式 `c11_kinds(reg)` 核登記
  `c11.error_kinds` **剛好**是這三種：列了 `reconcile_mismatch` 或 `data_revised` → `RegistrationError`（訊息寫 2.2、D10、2.3），
  少列、重複也拒絕。
- `reconcile_mismatch` **不算**（2.2「對不上只產生作業事件」、D10）。追查出是 **R 本身**錯，才用新函式
  `replay_error_event(recon_event, test_id, test_result_locked, asof)` 記一筆 `replay_error`：只能指向 `reconcile_mismatch`、
  一定要附一個在鎖定版**失敗**的測試；只是對不上不能記。
- `data_revised` **不算**：月結 `ledger_sha` 變了照 2.3「兩版判定取較嚴」處理，不進 C11。

### 2. 「已解決」：事件檔做得到的寫法

- 新事件種類 `error_resolved`：`values.resolves`＝原 `event_id`、`reason`、`evidence`；`dedup_key`＝(strategy, error_resolved, 原
  event_id)（不用 trigger_date，同一天兩筆錯誤不會互相蓋掉）；`supersedes` 不用（那是「更正」）。
- **只能**由 `resolution_event(errors, target_id, reason, evidence, reg, asof, nav, actions)` 產生，條件不成立 → `ForwardError`；
  `new_events` 收到 `extra_events` 裡的 `error_resolved` 或 `replay_error` → 拒絕（不准手動標）。
- 每種錯誤唯一合格的解決條件（`forward.C11_RESOLUTIONS`，登記檔 `c11.resolutions` 同一份，測試核兩邊一樣）：

| 錯誤 | 解決條件 | 程式怎麼核 |
|---|---|---|
| `data_gap` | `nav_filled` | 判定用的 R 淨值（M-l 綁的那本帳）在 trigger_date 有值 |
| `missing_action_suspect` | `action_present` | R 帳本的除權息有 (trigger_date, sid) |
| | `confirmed_none` | `c11.action_sources`（twse、finmind）裡 **2 個不同**來源都查過、結果 none；同一來源兩次、未登記的來源不算 |
| `replay_error` | `r_fixed` | 修正照 M3 `r_fix_ok` 合格（只用合成或 T0 前資料、舊版失敗新版通過、修正早於第一次用到）；不合格 → 不算解決，判定照 M3 兩版取較嚴 |

- 判定時（`c11_unresolved_events`，`e9_verdict` 傳這次的淨值和 R 除權息）**每筆 `error_resolved` 重核一次**：
  不成立、或指向不存在的錯誤事件 → `ForwardError`（拒絕判定，不默默當已解決、也不默默當未解決）。
- 同鍵更正（`supersedes`）只是把舊的換成新版那筆，**新版照樣要自己解決**；解決舊版不會順帶解決新版。

### 3. 未解決時怎麼判（這點和原規格讀法不同，請一起看）

未解決的錯誤事件都是 **R 本身**的問題（資料缺、可能漏除權息、R 程式錯），照 3.3「`undetermined` 只來自 R 本身」，
C11 記「無法判定」（`pass`＝None），E9 `undetermined`、原因寫「C11 有 N 筆未解決的資料或 R 程式錯誤事件，等解決才判；原因不是策略本身」；
T_end 後 20 個交易日仍未解決 → 照 3.3「建議移除、原因不是策略本身、由你決定」。這樣 etf 不會因為資料問題被當成策略失敗而判 fail。
別的要過的條已經不過 → 照舊 fail（`failed` 先於 `unknown`），所以塞假錯誤事件救不了一個本來不過的判定。
沒給事件檔 → 照舊 C11 不過（D7 沒有證據不算過）。

### 4. 探測重跑

- `c11_probe` 情境（窗內 `data_revised`，再用 `new_events` 寫一筆加「追查是 FinMind 補除權息」的同鍵更正）：新登記 → 未解決＝[]；
  用舊登記檔（含 `data_revised`、`reconcile_mismatch`）→ `RegistrationError`（/tmp/r6mut6_tools/c11_probe_v2.py，就是你那支加一段舊登記檔）。
  bind_probe 指到 wt-r6 的版本：/tmp/r6mut6_tools/bind_probe_wt.py。
- 測試：`test_s5_c11_kinds_must_be_exact_and_exclude_reconcile_and_revised`、`test_s5_reconcile_mismatch_and_data_revised_do_not_affect_c11`
  （probe 情境＋對帳差異，etf 恢復欄 C11 過、整體 pass）、`test_s5_same_key_correction_is_not_resolution`（probe 本身）、
  `test_s5_error_resolved_only_by_program_condition`、`test_s5_missing_action_suspect_resolution`、
  `test_s5_reconcile_counts_only_after_traced_to_replay`、`test_s5_registration_c11_matches_code`；
  `test_mh_c11_from_events_and_reg_kinds` 改成「未解決 → C11 無法判定、E9 undetermined、原因寫不是策略本身」。

---

## 二、中

### M-k　交易日曆、歷史長度由重放器從資料決定並核（已修）

- `forward_replay.check_tw_days_and_history(data, days, window_days)`，`run_tw_replay` 一開始就跑：
  - 交易日曆＝資料裡 **TAIEX** 有日K的日子（`tw_calendar`；別的股票多一列不會變成交易日）；`days` 要剛好等於 [T0, days[-1]] 的
    交易日，少一天、多一天（週六）、順序不對 → `ReplayError`（訊息列出少哪天、多哪天）。
  - 日K 要涵蓋 T0−`replay.tw_window_days`（登記讀，600）：最早一筆 ≤ 那天；或兩者之間只隔週末（容第一個交易日）；否則 `ReplayError`。
    沒有 TAIEX → 拒絕。
- 新函式 `tw_replay_days(data, t0, end)`：呼叫端（1 月 forward_io）直接用它產生 `days`。
- 你的 `bypass3.py` 重跑：days 少一天、插週六、日K只給 40 天 → 都 `ReplayError（M-k）`；回呼照舊拒絕；登記改 300 照舊帳本變。
- **連帶**：`known_state_etf` 原本從 2016-01-04 起跑，本機日K從 2015-01-05 才有，不滿 600 天 → 新檢查擋下。改成「本機資料裡第一個
  往前 600 日曆天都有日K的交易日」（2016-08-29）。結果：etf 規則 `excess_roll6(2026-11-30)`＝−21.99pp（原 −22.00pp），
  從高點跌幅 −37.28%（原 −37.28%），只差小數；`peak_since` 改 2016-08-29。草稿已重產。
- addendum 2.1／6「R 的輸入只有資料」段末加一句（照你說的，加了不必再送簽）。
- 測試：`test_mk_days_must_equal_data_trading_days`、`test_mk_calendar_is_taiex_days_only`、`test_mk_history_must_cover_window_days`。
- 沒做：美股重放的日曆／`us_signal_window_days` 必填（L-f、N15），照輕項 1 月一起做。

### M-l　判定用的淨值、成交綁核過 C2 的那本帳（已修）

- 新函式 `locked_parts(ledger, exp_id)`（從帳本取淨值、成交、沒成交的單、除權息、slip_model；core_satellite 淨值看整個帳戶、
  成交和沒成交的單只取個股那份；帳本有資金進出 → 拒絕）、`bind_to_locked(inputs, lk)`。
- `e9_verdict` 一開始就核：`nav` 每天的值（**絕對值**，容 1e-12；整本帳等比例縮放也算不同）、日子；`fills` 一筆一筆比帳本有的欄位
  （日、股、方向、股數、價、費用、模擬價、整張／零股股數；帳本記了 slip_model 每筆也要一樣）；`r_skipped` 的 (日、股、原因碼)。
  不同 → `ForwardError`。沒給 `nav`／`fills`／`r_skipped` → 直接從帳本取（成交沒有第二來源開盤價 → C4 照規則算未驗）。
- 2.3 兩版並報：`e9_two_versions` 讓鎖定版那次綁 `ledgers.locked`、現行版那次綁 `ledgers.current`（新輸入 `ledger_version`），
  兩次要用同一對帳本（ledger_sha 一樣）；不然兩版並報時現行版的判定沒辦法用現行版的淨值。
- 你的 `bind_probe.py`（兩版帳本淨值砍半、判定用 nav／fills 不變）重跑 → `ForwardError（M-l）`。
- 沒綁：`bench_nav`（基準帳本 `bench:0050` 是另一本，不在 C2 的那對裡）、`nav_history`（T0 前歷史）。這兩項照舊由呼叫端給；
  要綁的話 1 月 forward_io 接線時加。
- addendum 3.3／6 段末加一句（照你說的）。
- 測試：`test_ml_bind_probe_ledgers_differ_from_nav_refused`、`test_ml_nav_fills_skipped_must_equal_locked`、
  `test_ml_locked_parts_core_satellite_and_flows`、`test_ml_ledger_account_constant_matches_replayer`、
  `test_e9_two_versions_flip_takes_stricter`（加三種拒絕）。原有測試的合成輸入改成鎖定版帳本照判定用的 nav／fills 建（`relock`）。

### N6、N11、N17 補測試

| id | 測試 |
|---|---|
| N6 C10 方向 | `test_n6_c10_side_must_match`：R 買、網站同日同股賣 → 沒對應；走 e9_verdict etf 恢復欄 C10 不過、整體 fail |
| N11 nav_history 只能到 T0 | `test_n11_nav_history_only_up_to_t0`：歷史多到 T0 後一天 → 拒絕；到 T0 照判 |
| N17 只 revert src | `test_n17_revert_only_src_keeps_tests_refused`：暫存 repo 的修正 commit 同時改 `src/…/paper.py` 和 `tests/test_r5_ledger.py`；只把 src 改回、測試檔不動 → 拒絕（訊息列出 paper.py）；改回修正版又過；只改回測試也拒絕 |

---

## 三、addendum 改了什麼（review/r6/spec-v3-addendum.md 末節）

| 段 | 改法 | 狀態 |
|---|---|---|
| 4.1 `c11` 那一列 | 整列重寫：錯誤種類三種（不含 reconcile_mismatch、data_revised）、`replay_error` 怎麼來、`error_resolved` 的格式與四個解決條件、判定時重核、同鍵更正不算解決、**未解決 → C11 無法判定、E9 undetermined**、沒事件檔 → 不過 | **待分析師簽** |
| 2.1／6 R 只收資料 | 段末加 M-k 那句 | 你說加了不必再送簽 |
| 3.3／6 e9_verdict | 段末加 M-l 那句（含兩版並報綁 current） | 同上；「兩版並報綁 current」是我多加的半句，不同意請說 |

---

## 四、自我改壞（/tmp/r6mut6 複本；工具 /tmp/r6mut6_tools/mutate.py，結果 result_round1.txt、result_round2.txt）

做法：/tmp/r6mut6 是本 repo r6-forward 的本機 clone（3a6668b）加這次的工作樹改動（和 wt-r6 逐檔比對相同）；一次改一處，
跑三個 r6 測試檔（`-x`），失敗＝抓到；改完還原。基準：三檔 289 passed。

**第一輪 32／33 抓到**；沒抓到的 Mk6 補測試（`test_mk_calendar_is_taiex_days_only`）後第二輪抓到 → **33／33**。

| 組 | 改壞 | 結果 |
|---|---|---|
| S5（14） | S5a 錯誤種類不核、S5b 又准 reconcile_mismatch／data_revised、S5c 同鍵更正算解決、S5d 判定不重核 error_resolved、S5e resolution_event 不核條件、S5f new_events 收手寫 error_resolved／replay_error、S5g confirmed_none 一個來源、S5h 不限登記來源、S5i 未解決改回「不過」、S5j replay_error 不要失敗測試、S5k r_fixed 不核 r_fix_ok、S5l 指向不存在事件不拒絕、S5m nav_filled 不看那天、S5n action_present 不比 sid | 14／14 |
| N6、N11、N17 | 你的 N6、N11、N17 原樣 | 3／3 |
| M-k（6） | Mk1 不核、Mk2 少一天照跑、Mk3 不核歷史、Mk4 差 30 天內都算夠、Mk5 長度寫死 600、Mk6 日曆用全部日K | 第一輪 5／6，第二輪 6／6 |
| M-l（10） | Ml1 不綁、Ml2 nav 只比比例（＝bind_probe）、Ml3 成交只比筆數、Ml4 r_skipped 不比、Ml5 現行版也綁 locked、Ml6 不核 slip_model、Ml7 core_satellite 不濾個股那份、Ml8 資金進出不拒、Ml9 nav 日子不比、Ml10 兩版不核同一對帳本 | 10／10 |

S5b 第一個失敗的是 `test_threshold_change_in_reg_changes_verdict`（改了常數後合成登記檔過不了 `c11_kinds`），單跑
`test_s5_c11_kinds_must_be_exact…` 也會抓到。

---

## 五、沒做、或要說明的

- L-e（`fixes_present` 是文字比對）照你的建議：登記時另在 `r_lock.commit` 跑 `tests/test_r5_ledger.py` 留紀錄，1 月做。
- L-f／N15（美股 `us_signal_window_days` 必填）、N4、N10、N13：輕項，1 月一起做；L-b、L-c、L-d 照舊。
- C11 未解決改成「無法判定」是規格讀法的改動（第一節第 3 點），在 c11 那一列寫明，等你簽。不同意的話改回「不過」只要改一行
  （`e9_verdict` 的 C11 `_chk`）和兩個測試。
- `known_state` 起跑日改 2016-08-29（第二節 M-k）；數字只差小數。
