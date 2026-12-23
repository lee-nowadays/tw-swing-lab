# 第六輪：程式第 4 次審查回應 — 交易員（回應 A-codereview4）

對象：wt-r6 分支 r6-forward（HEAD 372e563）工作樹，改動已 `git add`、**沒 commit**。
改的檔：`src/twswing/forward.py`、`tests/test_forward.py`、`scripts/r6_registration.py`。
草稿 `config/r6_registration.draft.json` 用腳本重產（照舊不 add；和改前比只差 `c11`（多 `cutoff`、兩條 conditions 改寫）和
`judge_lock.files` 的 forward.py sha）。規格文字：`review/r6/spec-v3-addendum.md` 的 c11 列加上你的上限規則和 M-m、M-n，
**標待簽**。docs/r6 那份還沒動（簽完再同步）。
測試：`PYTHONPATH=src python -m pytest tests -q --continue-on-collection-errors` → **607 passed、5 errors**
（改前 602 passed；多 5 個新測試；5 errors 照舊是缺 sqlalchemy／fastapi；log：/tmp/r6mut8_tools/full.log）。

---

## 一、嚴重 S6　C11 的時間上限（已照你的規則修）

### 程式

- 新函式 `c11_cutoff(calendar, T_end, asof, grace)` → `(cutoff, F)`：F＝T_end 後第 `undetermined_grace_days`（20）個交易日，
  cutoff＝min(asof, F)；日曆還沒到 F → cutoff＝asof。
- `c11_unresolved_events(..., *, cutoff, responses=None)`：`cutoff` 改成**必填**關鍵字（不給就 TypeError，不會默默不設界線）。
  只看 `detected_on` ≤ cutoff 的事件，三種都一樣：
  - 錯誤事件（data_gap／missing_action_suspect／replay_error）；
  - `error_resolved`；
  - 同鍵更正（`supersedes`）——F 之後的更正不會讓 F 那天就在的錯誤消失。
  相關事件沒有 `detected_on` → `ForwardError`（判不了判定當天知不知道）。
  另加：解決事件的 `detected_on` 早於它指向的錯誤的 `detected_on` → 拒絕（`resolution_event` 產生時也擋）。
- `e9_verdict`：用日曆算 cutoff 傳進去。asof ≥ F 時以 F 那天為準：那時仍未解決 → 最終 `undetermined`、`e9_remove`；
  之後才解決也不翻成 pass。F 之後才產生的錯誤或解決事件由 `c11_late_events` 挑出，**只**記在
  `Verdict.notes`（「T_end 後第 20 個交易日（F）已定案……不改判定，只列提醒；要恢復得重走一個新的恢復窗（S6）」）和
  `Verdict.dropped["c11_events"]`（n、ids、cutoff）。`e9_verdict` 事件的 values 只有 state、reason，notes／dropped 不進去，
  所以 F 之後補事件**不會**讓 `new_events` 產生新的 e9_verdict 去 supersede 舊的。

### 測試（3 個，你要的三種情境）

| 測試 | 內容 |
|---|---|
| `test_s6_resolution_after_asof_not_used` | P1：解決事件在 T_end 後第 41 個交易日；asof＝T_end、T_end＋5、T_end＋20 重判都是 undetermined（＋20 那次 final）；`c11_cutoff` 兩種情形；解決日早於偵測日 → 拒絕 |
| `test_s6_resolution_after_f_stays_final_undetermined` | asof＝T_end＋45、解決在第 41 天 → 仍是最終 undetermined、`_proposed`＝(removed, e9_remove)、dropped／notes 有列；state、reason 和 asof＝F 那次一樣；對照：第 11 天、第 20 天（F 當天）解決 → pass、final |
| `test_s6_error_detected_after_asof_or_f_not_used` | 窗內的 data_gap 在 T_end 後第 6 天才偵測：asof＝T_end、第 5 天 → pass；第 6 天 → undetermined（未定案）；F 之後才偵測到的錯誤 → asof＋45 仍 pass、只列提醒；F 之後的同鍵更正不改 F 時的狀態；沒有 detected_on → 拒絕 |

你的探測 P1 用新證據格式重跑（/tmp/r6mut8_tools/probe5.py）：asof＝T_end＋20 → undetermined、final、e9_remove；
asof＝T_end＋45 → 一樣，`dropped.c11_events.n`＝1。原本的 s5_probe4.py 在 P1 第二步就被 M-m 擋下（解決事件產生不了）。

### 沒做的（照你說的 1 月）

C1 缺淨值、`r_fix_pending` 那條路在 F 之後補齊還是會翻（既有行為）。同一條上限規則 1 月一起套，addendum c11 列末尾有註記。

## 二、中 M-m　confirmed_none 的證據（已修）

- `evidence.checks` 每筆要附 `queried_at`（帶時區）、`response_file`、`response_sha256`。條件：
  - `queried_at` 在錯誤事件 `detected_on` 當天 00:00（台北）以後、解決日（解決事件的 `detected_on`）當天以內；
  - `responses[response_file]`（原始 bytes）重算 sha256 要等於 `response_sha256`；沒給檔 → 不成立；
  - 兩個來源不能附同一份回應檔（同 sha）；
  - 仍要 2 個**不同**的登記來源、result＝none。
- 產生時（`resolution_event(..., responses=)`）和判定時（`e9_verdict` 的新輸入 `c11_responses`，`{response_file: bytes}`，照
  `dist_bytes` 的做法給原始 bytes）都重算；判定時檔被換掉或沒給 → 重核不成立 → 拒絕判定。
- 測試 `test_mm_confirmed_none_needs_query_time_and_response_sha`：你的 P2（兩行文字）在產生時和直接寫進事件檔兩條路都拒絕；
  查詢時間在偵測日前、解決日後、沒時區；sha 對不上；檔名不存在；兩來源同一份檔；沒給檔；判定時檔被換、沒給檔 → 都拒絕。
- 限制（照實說）：sha 只證明回應檔從記解決那天起沒被換，**不**解析檔案內容是不是真的「沒有」；`queried_at` 也還是呼叫端寫的，
  只是被夾在偵測日和解決日之間。1 月 forward_io 存檔時可以把下載時間、來源 URL 一起寫進檔裡再核，這次沒做。

## 三、中 M-n　r_fixed 的 first_use_time（已修）

- 新函式 `first_use_date(events, strategy)`：事件檔裡該策略最早的 `e9_verdict`／`two_version_verdict` 的 `detected_on`
  （strategy＝all → 所有策略最早的）。`resolution_check` 用這天 00:00（台北）當 first_use_time 傳給 `r_fix_ok`
  （detected_on 只有日期，取當天最早＝最嚴；判定當天才 commit 的修正算晚）。
- 呼叫端給的 `first_use_time`（有這個鍵時）只核對：台北日期不同、或事件檔已有判定卻給 None（你的 P4）→ 不成立。
- 另加：`commit_time` 不能晚於解決日當天。
- 判定時重核用 **cutoff 當時的整份事件檔**，不是呼叫端當初傳給 `resolution_event` 的那份：只傳不含判定事件的子集騙過產生那一步，
  判定時照樣拒絕。
- 測試 `test_mn_first_use_time_from_event_file`：first_use_date（別的策略不算、all 取最早、two_version_verdict 也算）；P4；
  給的日期不同；修正晚於判定、判定當天才修 → 不合格；給對的日期 → 成立；子集繞過 → 判定時拒絕。
- 既有的 `test_s5_reconcile_counts_only_after_traced_to_replay` 原本 commit 在 2/1、解決日寫 1/6（commit 晚於解決日），
  改成解決日 2/1，並加一個「commit 晚於解決日 → 拒絕」的斷言。

## 四、其他跟著改的

- 測試 fixture：`e9_inputs` 造的錯誤事件、`test_mh_c11_from_events_and_reg_kinds` 的手寫事件補 `detected_on`；直接呼叫
  `c11_unresolved_events` 的地方補 `cutoff=win.end`；`test_s5_missing_action_suspect_resolution` 的 confirmed_none 改用新證據格式。
  斷言本身沒放寬。
- `scripts/r6_registration.py` 的 `C11`：加 `cutoff` 一段（上限規則全文），conditions 的 confirmed_none、r_fixed 改寫，標待簽。

## 五、自我改壞（/tmp/r6mut8 複本，腳本 /tmp/r6mut8_tools/mut8.py，每個改完還原，wt-r6 沒動）

| # | 改壞 | 結果（第一個抓到的測試） |
|---|---|---|
| S6a | 解決事件不看 cutoff | 抓到（test_s6_resolution_after_asof_not_used） |
| S6b | 錯誤事件不看 cutoff | 抓到（test_s6_error_detected_after_asof_or_f_not_used） |
| S6c | cutoff 只取 asof、不取 min(asof, F) | 抓到（test_s6_resolution_after_asof_not_used） |
| S6d | F 之後的同鍵更正照用 | 抓到（test_s6_error_detected_after_asof_or_f_not_used） |
| S6e | 解決日可早於偵測日 | 抓到（test_s6_resolution_after_asof_not_used） |
| Mm-a | 不重算回應檔 sha | 抓到（test_mm_…） |
| Mm-b | 不核查詢時間 | 抓到（test_mm_…） |
| Mm-c | 兩來源可同一份回應檔 | 抓到（test_mm_…） |
| Mm-d | 沒給回應檔就放過 | 抓到（test_mm_…） |
| Mn-a | 用呼叫端給的 first_use_time | 抓到（test_mn_…） |
| Mn-b | 給的 first_use_time 不核對 | 抓到（test_mn_…） |
| Mn-c | first_use 只看 two_version_verdict | 抓到（test_mn_…） |
| Mn-d | 判定當天的修正算早（取當天結束） | 抓到（test_mn_…） |
| Mn-e | commit 可晚於解決日 | 抓到（test_s5_reconcile_counts_only_after_traced_to_replay） |
| Mn-f | 判定重核只用那筆錯誤、不用 cutoff 時整份事件檔 | 抓到（test_mn_…） |

15 個全抓到；跑完 `diff` 確認複本的 forward.py 已還原成和 wt-r6 一樣。

## 六、addendum

c11 列加上（標**待簽**）：時間上限（S6，你的引文照寫，再加「沒有 detected_on → 拒絕」「解決日早於偵測日 → 拒絕」「提醒記在
Verdict.notes、dropped.c11_events」）、M-m 證據格式、M-n 由事件檔算；末尾註記 C1／`r_fix_pending` 1 月套同一規則。
2.1／6 M-k、3.3／6 M-l 你已簽，沒動。輕 L-g、L-h、L-i 沒做，照第六節 1 月做。
