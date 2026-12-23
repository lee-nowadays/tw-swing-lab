# 第六輪：程式第 5 次審查（最終簽核）— 分析師 A

對象：wt-r6 分支 r6-forward b234c56（對 372e563 的 diff：forward.py、test_forward.py、scripts/r6_registration.py）。對照 A-codereview4、T-coderesponse4、spec-v3-addendum c11 列。
做法：讀 diff；探測、改壞都在 /tmp/r6mut9（clone b234c56，改完已還原，`git status` 只有我複製進去的草稿）；腳本 /tmp/a6s/r5/。wt-r6 沒改。
測試：`PYTHONPATH=src python -m pytest tests -q --continue-on-collection-errors` → **607 passed、5 errors**（缺 sqlalchemy／fastapi），和交易員相同。
草稿 `config/r6_registration.draft.json`：`c11` 多 `cutoff`、conditions 改寫；`judge_lock.files` 的 forward.py sha＝b234c56 那份 ✓。

---

## 一、新引入的嚴重

**沒有。**

## 二、複審 A-codereview4

| 項 | 結果 |
|---|---|
| S6 時間上限 | **修好**。`c11_cutoff` 算 F＝T_end 後第 20 個交易日、cutoff＝min(asof, F)；`cutoff` 是必填關鍵字；錯誤、`error_resolved`、同鍵更正都只看 `detected_on` ≤ cutoff；F 之後的事件只進 `notes`／`dropped.c11_events`，`e9_verdict` 事件的 values 不含它們，不會產生新的 e9_verdict 去 supersede。 |
| M-m | **修好**。`queried_at` 夾在偵測日和解決日之間、回應檔產生時和判定時都重算 sha、兩來源不能同一份。交易員自己說的限制（sha 不解析內容、`queried_at` 仍是自報）照實寫了，同意 1 月 forward_io 補。 |
| M-n | **修好**。`first_use_date` 從事件檔算（只看 final 才寫的 e9_verdict 和 two_version_verdict，所以未定案前修好仍可合格，合理）；給的值只核對；判定時用 cutoff 當時整份事件檔重核，子集繞過被擋。 |

## 三、探測重跑（/tmp/a6s/r5/s5_probe5.py，新證據格式）

| 探測 | 結果 |
|---|---|
| P1a asof＝T_end＋20、未解決 | undetermined、final、`e9_remove` ✓ |
| P1b 解決在第 41 天；asof＝＋5／＋20／＋45 | 都 undetermined（＋20、＋45 final、e9_remove；＋45 有 dropped n＝1 和提醒句）✓ |
| P1c 解決在 F 當天／F＋1，asof＋45 | pass／undetermined ✓（邊界正確） |
| P1e 日曆截短、asof 在日曆外 | DataMissing ✓（不會因日曆短而算不到 F） |
| P2 手寫純文字證據（直接寫檔、經 resolution_event） | 都拒絕 ✓ |
| P2c／P2d 判定時回應檔被換、沒給 | 拒絕判定 ✓；正確檔 → pass ✓ |
| P3 data_gap 偵測當天 nav_filled | 仍成立（輕 L-h，1 月） |
| P4／P4b／P4c first_use_time＝None、修正晚於判定、子集繞過 | 都拒絕 ✓；P4d 修正早於判定 → 成立 ✓ |
| P5 C10 不過＋C11 未解決 | fail、原因句沒提 C11（L-g，1 月） |
| P6 兩版取較嚴 | ✓ |
| P7 F 之後才偵測的錯誤、asof＋45 | pass 維持、列提醒 ✓（照 c11 列） |
| P1d 解決事件 `detected_on` 倒填（事件檔順序排在 F 那天 final 的 e9_verdict 之後） | **照收 → pass、live_half**（見 M-p） |
| P1f／P1g 錯誤事件 `detected_on` 寫成 `YYYY/MM/DD` 或帶時間 | **被靜默濾掉 → pass、live_half，提醒也不列**（見 M-o）；P8：`trigger_date` 格式不對同樣被濾掉，是既有同類 |

## 四、自己改壞（/tmp/a6s/r5/mut5.py，和交易員 15 個不重複）

| # | 改壞 | 結果 |
|---|---|---|
| A1 | `queried_at` 上限放寬到解決日隔天 | 抓到（test_mm_…） |
| A2 | first_use 取最晚的判定 | 抓到（test_mn_…） |
| A3 | F 晚一天（after[grace]） | 抓到（test_s6_resolution_after_asof_not_used） |
| A4 | 判定時不擋「解決日早於偵測日」（產生時仍擋） | **沒抓到**（輕 L-j） |
| A5 | 給 None 的 first_use_time 不核對 | 抓到（test_mn_…） |
| A6 | 判定重核 first_use 時拿掉判定事件 | 抓到（test_mn_…） |

A4 影響小：confirmed_none 在那種情形查詢時間區間是空的、本來就不成立；nav_filled／action_present 的結果和正常日期的解決一樣。補一個直接寫檔的測試即可。

## 五、中（不擋簽核）

- **M-o　日期欄位格式不核，格式錯就靜默放過（fail-open）**：`detected_on`、`trigger_date` 都是字串比大小；格式不是 `YYYY-MM-DD`（斜線、帶時間）的錯誤事件會被濾掉，C11 變 pass、建議 `live_half`，連提醒都不列。`trigger_date` 是既有同類，`detected_on` 是 S6 新增的同一類，所以列中不列嚴重；正常路徑（new_events／resolution_event 用 asof）不會產生，但 forward_io 若傳 `datetime.isoformat()` 就會中。**建議登記前改**（forward.py 在 judge_lock，登記後改要兩位簽）：`_detected` 和 C11 用的 `trigger_date` 用 `date.fromisoformat` 且長度 10 核，不合 → ForwardError；補一個測試。c11 列「沒有 detected_on → 拒絕」改成「沒有或格式不是 YYYY-MM-DD → 拒絕」。
- **M-p　`detected_on` 沒進 event_id、也不核檔內順序**：`resolution_event(asof=…)` 的解決日由呼叫端給，F 之後才做的解決可以倒填成 F 以前（查詢時間一起倒填）就翻成 pass。和直接刪錯誤事件同一層級（事件檔本來就沒有 hash 鏈），不算新漏洞；但 S6 讓 `detected_on` 變成關鍵欄位，1 月 forward_io 應：事件檔依寫入順序 `detected_on` 不可遞減，違反 → 拒絕判定；asof 由 forward_io 用當天日期帶入，不收外部參數。

## 六、輕
- L-j　A4：判定時「解決日早於偵測日」的檢查沒有測試（只測了產生那一步）。
- L-k　c11 列「判定時用 F 當時的整份事件檔重核」→ 改成「cutoff（min(asof, F)）當時」，和程式一致。
- L-g、L-h、L-i、C1／`r_fix_pending` 套同一上限規則：照交易員說的 1 月做，同意。

## 七、addendum c11 列

**簽**（S6 上限規則、M-m、M-n 三段文字和程式一致；P1、P2、P4 都照文字行為）。建議同步時順手加 M-o 那半句和 L-k 措辭，不影響本次簽核。
登記 commit 前提醒：docs/r6/spec-v3-addendum.md 還沒同步，同步後 spec_sha256 跟著變、草稿重產。

addendum 全部條文兩位已簽。

簽核：同意
