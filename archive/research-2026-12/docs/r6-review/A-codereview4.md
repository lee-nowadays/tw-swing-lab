# 第六輪：程式第 4 次審查（最終複審）— 分析師 A

對象：wt-r6 分支 r6-forward 372e563（對 3a6668b 的 diff）。對照 A-codereview3、T-coderesponse3、spec-v3-addendum 末節。
做法：讀 diff；探測、改壞都在 /tmp/r6mut7（本機 clone 372e563，改完已還原，`git status` 乾淨）；探測腳本 /tmp/a6s/r4/。wt-r6 沒改。
測試：`PYTHONPATH=src python -m pytest tests -q --continue-on-collection-errors` → **602 passed、5 errors**（缺 sqlalchemy／fastapi），和交易員相同（log：/tmp/a6s/r4_full_wt.log）。

---

## 一、新引入的嚴重

**S6　`error_resolved` 沒有時間界線：判定會用 asof 之後才產生的解決事件（偷看未來），而且 T_end＋20 交易日定案後再解決，「建議移除」會翻成 pass。**
`c11_unresolved_events` 收事件檔裡所有 `error_resolved`，不看 `detected_on`，也不看 asof、不看定案日。
探測（/tmp/a6s/r4/s5_probe4.py，P1）：etf 恢復欄，窗內一筆 `missing_action_suspect`：
- asof＝T_end＋20、沒有解決 → `undetermined`、final＝True（→ `e9_remove`），符合 3.3。
- 加一筆 `confirmed_none` 解決事件，`detected_on`＝T_end 後第 41 個交易日：**asof＝T_end＋20 重判 → pass**（用了 asof 之後的事件）；asof＝T_end＋45 → pass、final。

後果：(1) 用同一份事件檔重跑歷史判定，結果和當天不同（偷看未來）。(2) 3.3「不延長交易窗、T_end 後 20 交易日仍無法判 → 建議移除」實際上沒有截止：任何時候補一筆解決事件，就把最終的「建議移除」翻成「建議半額恢復」（`live_half`），而且 `new_events` 會用新的 e9_verdict 事件 supersede 舊的。這是真錢方向的翻盤；再加上中 M-m（`confirmed_none` 的證據是呼叫端自己寫的），補一筆就能翻。`c11` 在登記檔、登記後不准改，必須登記前修。

改（可簽的上限規則，寫進 addendum c11 列）：
> C11 只看 `detected_on` ≤ min(asof, F) 的事件（錯誤事件和 `error_resolved` 都一樣），F＝T_end 後第 `undetermined_grace_days`（20）個交易日。F 之後產生的解決事件不改判定：asof ≥ F 時，E9 以 F 那天的事件為準；那時仍未解決 → 最終 `undetermined`、建議移除、原因不是策略本身，由使用者決定；之後才解決也不會翻成 pass，要恢復得重走一個新的恢復窗。F 之後才發現的錯誤事件同樣不改已定案的判定，只在報告列出提醒。

測試：asof 之後的解決事件不算；F 之後的解決事件在 asof＞F 仍判最終 undetermined；asof 之後才偵測到的錯誤事件不算。
（C1 缺淨值、`r_fix_pending` 那條路在 F 之後補齊也會翻，這是既有行為、不算新引入；建議同一條規則一起套，1 月做即可。）

---

## 二、複審 A-codereview3

| 項 | 結果 |
|---|---|
| S5 錯誤種類 | **修好**。`c11_kinds` 核「剛好三種」，列 `reconcile_mismatch`／`data_revised`、少列、重複都拒絕。`reconcile_mismatch` 只有附鎖定版失敗測試才變 `replay_error`。 |
| S5 已解決 | **修好（定義與程式一致）**。`error_resolved` 只由 `resolution_event` 依條件產生；`new_events` 收到手寫的 `error_resolved`／`replay_error` 拒絕；判定時每筆重核，不成立或指向不存在的錯誤 → 拒絕；同鍵更正不算解決。時間界線見 S6，證據強度見 M-m、M-n。 |
| M-k | **修好**。`days` 要等於資料裡 TAIEX 的交易日，日K要涵蓋 T0−600。`known_state` 起跑日改 2016-08-29，數字只差小數，同意。 |
| M-l | **修好**。nav（逐日絕對值）、fills（逐欄）、r_skipped 綁 `ledgers.locked`；兩版並報時現行版綁 current、兩次要用同一對帳本。交易員多加的「現行版綁 current」半句：**同意**（不加的話，現行版那次判定會用鎖定版淨值，兩版並報就沒意義了）。core_satellite 的成交照 `sleeve` 濾，重放器每筆成交都有記 sleeve ✓；有資金進出就拒絕 ✓。 |
| N6、N11、N17 | **補了**。我自己改壞（/tmp/a6s/r4/mut4.py）：N6（C10 不比方向）、N11（nav_history 不限 T0）、N17（`fixes_present` 只看 tests/）→ 都抓到。 |

## 三、探測重跑（/tmp/r6mut7）

| 探測 | 結果 |
|---|---|
| c11_probe 原版（舊登記 error_kinds） | `RegistrationError`（列了 data_revised、reconcile_mismatch）✓ |
| c11_probe v2（新登記） | 未解決＝[] ✓ |
| bypass3：回呼 | ReplayError ✓ |
| bypass3：days 少一天／插週六／日K只給 40 天 | 都 ReplayError（M-k）✓ |
| bypass3：登記 tw_window_days 改 300 | 帳本變（從登記讀）✓ |
| bind_probe：兩版帳本淨值砍半、判定 nav 不變 | ForwardError（M-l）✓ |
| P1 asof 之後／F 之後的解決事件 | **照收、翻成 pass**（S6） |
| P2 手寫 `error_resolved`（`confirmed_none`，evidence 只是兩行文字）直接放進事件檔 | 照收（M-m） |
| P3 `data_gap` 偵測當天就用 `nav_filled` 解決 | 成立（輕 L-h） |
| P4 `r_fixed` 證據寫 `first_use_time`＝None，事件檔已經有用過那段帳本的 e9_verdict | 照收（M-n） |
| P5 C10 不過＋C11 未解決 | fail（failed 先於 unknown，同意）；原因句沒提 C11（輕 L-g） |
| P6 兩版翻盤 | pass vs undetermined → undetermined；undetermined vs fail → fail ✓ |

改壞補充（mut4.py）：C11 未解決改回「不過」、跳過解決事件重核、有資金進出不拒 → 都抓到。

---

## 四、「無法判定」vs「不過」：表態

**同意改成無法判定，條件是加上 S6 的上限規則。**
理由：未解決的三種錯誤（資料缺、可能漏除權息、R 程式錯）都是 R 本身的問題，照 3.3 只有這類會產生 undetermined；判成 fail 會把原因寫成策略，報告會誤導人。而且其他要過的條件已經沒過的話照樣判 fail（failed 先於 unknown），塞假的錯誤事件也救不回來。
會不會永遠卡在無法判定、不被處理：**程式不會**。T_end 後第 20 個交易日 final＝True → `e9_remove`（建議移除，由使用者決定），恢復欄最終的處理和 fail 一樣（都是 removed），只差 20 個交易日讓 R 補資料，原因句不同。真正的漏洞在另一個方向：定案後還能翻成 pass，這就是 S6。另外，這條只管 E9（晉升／恢復）；etf 退回後在恢復窗裡本來就是模擬、沒有真錢，所以無法判定的這段期間不會有真錢曝險。實際下單的降級走 E10，不受 C11 影響。

## 五、中（不擋簽核，登記前建議做）

- **M-m　`confirmed_none` 的證據是呼叫端寫的**：程式只數 `evidence.checks` 裡有幾個不同來源寫著 none，不核查詢本身。改：每筆 check 要附 `queried_at`（要晚於錯誤事件的 `detected_on`、≤ asof）和存下來的查詢回應檔 `response_sha256`；判定時重算檔案的 sha，對不上就拒絕。
- **M-n　`r_fixed` 的 `first_use_time` 讓呼叫端自報**：M3 要求修正要早於第一次用到那段帳本的判定，但這個時間在事件檔裡就查得到（該策略最早的 `e9_verdict`／`two_version_verdict` 事件的 `detected_on`）。改：由 `resolution_check` 從事件檔自己算，給的值只用來核對。

## 六、輕
- L-g　fail 的時候，如果 C11 還有未解決的事件，原因句應該加一句「另有 N 筆 R 本身的錯誤未解決，部分不過可能和它有關」，免得使用者把原因全看成策略。
- L-h　`data_gap` 照規格是「整天沒價格、R 不往前」，這時 C1 已經會先判 undetermined，所以 C11 的 `data_gap`／`nav_filled` 等於重複檢查，沒有壞處。但事件的 values 應該註明是整天缺價；單一股票缺價不能用 `nav_filled` 解決（P3：偵測當天就能解決）。
- L-i　M-k 的「容第一個交易日」只允許中間隔週末：如果 T0−600 剛好落在連假（例如春節），資料再完整也會被拒絕。現在登記的 T0 不受影響，1 月改成「中間沒有 TAIEX 交易日」就好。
- L-e、L-f／N15、N4、N10、N13、L-b～L-d：照交易員說的 1 月做，同意。

## 七、addendum 逐段

| 段 | 表態 |
|---|---|
| 4.1 `c11` 列（S5 改寫） | **不簽**：錯誤種類、`error_resolved` 格式、四個解決條件、同鍵更正、未解決 → 無法判定、沒有事件檔 → 不過，這些都同意；**要加 S6 的上限規則那段**（第一節引文）。加了之後再送簽；M-m、M-n 建議一起寫進去。 |
| 2.1／6 M-k 加句 | **簽**（「[T0, 最後一天]」寫法沒問題，T0 那天本來就是交易日） |
| 3.3／6 M-l 加句（含現行版綁 current） | **簽** |
| 其餘末節各段 | 維持上次的簽核 |

## 八、簽核前要做
1. S6：在 `c11_unresolved_events`／`e9_verdict` 加 `detected_on` ≤ min(asof, F) 的界線，補三個測試；addendum c11 列加上上限規則後送簽。
2. （建議）M-m、M-n。

簽核：不同意（1 項嚴重）
