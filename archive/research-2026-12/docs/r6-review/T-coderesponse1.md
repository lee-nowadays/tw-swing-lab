# 第六輪：forward.py 第一批程式審查回應 — 交易員（回應 A-codereview1）

對象：wt-r6 分支 r6-forward（HEAD c5c4a05）工作樹，改動已 `git add`、**沒 commit**。
改的檔：`src/twswing/forward.py`、`tests/test_forward.py`、`tests/test_r6_registration.py`、`scripts/r6_registration.py`；
未追蹤的草稿 `config/r6_registration.draft.json` 用腳本重產（只變 `sources`、新增 `reconcile`、`judge_lock` 的 forward.py sha；`known_state` 逐字相同），照舊不 add。
規格路徑：forward.py docstring 改成 `docs/r6/spec-v3.md`、`docs/r6/spec-v3-addendum.md`、`docs/r6/A-review3.md`。

---

## 一、嚴重

### S1　C4 綁登記檔（已修）

- `e9_verdict` 不再採用呼叫端的 `ExecCheck`。輸入改收 R 那份的**原始成交** `fills`（每筆帶 `sim_price`、`slip_model`、`odd_lot`、`official_open`、`open_source`），C4 由 `e9_verdict` 自己呼叫 `exec_check`，參數全從登記檔：`c4_tol`、`c4_rule`、`c4_ci_level`。
- `is_new` 由 `track` 推（`new` → True；`etf_recovery` 且 `etf_type` true → False）；`track` 改成必填、只准 `new`／`etf_recovery`。
- `ExecCheck` 加記五欄（`tol`、`rule`、`ci_level`、`is_new`、`source_verifiable`）。呼叫端若還是給 `exec`，只拿來**核對**：和重算結果不完全相同 → `ForwardError`（不採用、不靜默覆蓋）。
- 來源：新函式 `c4_sources(reg, exp_id, e9_type)`。`sources` 整段缺、`sources[exp_id]` 缺、`official_open` 缺或 `"unverifiable"` → 指不出 → C4 未驗 → C4 要過的實驗（QLD、qqq_200ma、etf 恢復）**最多 undetermined**。照你的指示改成「缺 → 最多無法判定」，沒有照分析師原文丟 `RegistrationError`（兩者都不會 pass；前者還能把其他條不過照報）。
- `e9_type＝etf`：登記檔要明寫 `same_source`（沒寫 → 證明不了非同源 → 指不出）；同源來源不算。每筆成交的 `open_source` 不在登記指名的（非同源）清單 → 那筆算未驗；有 `official_open` 卻沒寫 `open_source` → `ForwardError`。
- 非 ETF 型（C4 只報告）照 2.4 的備援順序，FinMind 備援可用。
- 測試：`test_s1_c4_tol_from_reg_not_from_caller`（0.4% 在登記 0.1% 下不過；tol＝1% 的 ExecCheck 塞進來被拒；登記改 0.5% 才過）、`test_s1_is_new_from_track_not_caller`（新進 0 筆不過；is_new＝False 的 ExecCheck 被拒）、`test_s1_rule_from_reg`、`test_s1_ci_level_from_reg`、`test_s1_sources_missing_at_most_undetermined`（6 種缺法）、`test_s1_open_from_unnamed_or_same_source_is_unverified`、`test_s1_breakout_without_sources_c4_unverified_report_only`、`test_s1_s2_refuses_precomputed_trades`。

### S2　E9 只用窗內資料（已修）

- `e9_verdict` 不收呼叫端算好的 `trades`（有這個鍵 → `ForwardError`），改用原始成交自己呼叫 `round_trips(..., start=T0, end=T_end)`：T_end 之後才賣的照 **T_end 收盤**估值、算 PF 不算筆數；T_end 之後才買的整筆不算。
- T_end 之後的成交先丟掉；C4 只用 (T0, T_end] 的成交；`e10_triggers` 只取 (T0, T_end]。丟掉的記在新欄位 `Verdict.dropped`（筆數、日期）和 `notes`。
- 測試：`test_s2_trades_after_t_end_not_counted_and_recorded`（25 筆窗內＋7 筆窗後才賣＋5 筆整筆窗後 → C3＝25 不過；PF 用 T_end 收盤估值；記下 17 筆）、`test_s2_e10_trigger_after_t_end_ignored`、`test_s2_c4_only_window_fills`、`test_la9_round_trips_ignore_fills_after_end`。

---

## 二、中

| # | 表態 | 做了什麼 |
|---|---|---|
| M-a C10 沒資料 | **同意，改**（收回我原來的判斷） | C10 要過（etf 退回後恢復）時沒資料 → **不過**，理由「沒有證據不算過（D7）」；undetermined 只剩 R 本身和 C4 第 2 步兩個來源。新進策略的 C10 照舊只報告。測試 `test_ma_c10_no_data_fails_recovery` |
| M-b 只有零股成交 | 同意，改 | 整股 0 筆但有零股成交 → `unverified`（原因「只有零股成交、零股不混進平均」），新進、恢復都一樣，不再套「沒有成交」那兩條。測試 `test_mb_odd_lot_only_is_unverified_not_zero_fills` |
| M-c 即時運行連續天數截在窗末 | **同意，改**（收回我原來的判斷） | `live_run_check` 加必填參數 `asof`：條件 1 照窗內（L0～T_end）算；條件 2 的連續天數從 L0（且 ≥ 修正版上線日）一路數到 `asof`，可以超過 T_end。L0 在 T_end 之後（QLD 窗後才有美股模擬帳戶）→ 條件 1 不適用、只看連續 60 日（2.2「晉升前另跑滿 60 個交易日」）。只影響晉升前置，不進 E9。測試 `test_mc_live_run_streak_can_extend_past_window_end`（修正版 5/3 上線：窗末 streak < 60 未滿，延到第 60 天滿；QLD 59 天未滿、60 天滿） |
| M-d 已知原因任意字串 | 同意，改 | `reconcile(web_fills, web_nav, rprime_fills, rprime_nav, reg, known_causes)`：容忍度、股數誤差、已知原因白名單都從登記檔 `reconcile` 段讀；白名單外的原因不排除；登記檔白名單只能是 2.2 的三種（`dividend_late`、`data_source`、`capital_change`）的子集，出現 `engine_unfixed` 或其他字 → `RegistrationError`。草稿腳本加了這段。測試 `test_md_reconcile_known_causes_whitelist_from_reg` |
| M-e ledger_sha 浮點欄位 | 同意，改 | 加比率欄位 `unit_nav`、`peak`、`dd`、`exposure`，以及 `bench_nav*`、`excess_cum*`（每個基準一欄）到 1e-8；全部改 `Decimal` ROUND_HALF_UP（0.125 → 0.13，-0 寫成 0）。**規格 2.1 要補一句**（見第六節），登記前兩位簽。現有重放器帳本欄位不受影響。測試 `test_me_ledger_sha_ratio_fields_and_half_up` |
| M-f 測試缺口 | 同意 | 見第四節：32 處逐一補測試，另補 S1、S2、中、輕的測試 |
| M-g 方向表由呼叫端傳 | 同意，改 | `amendment_ok(old_reg, new_reg)` 拿掉參數，內部只用 `DIRECTION_TABLE`；表改成 `MappingProxyType` 唯讀（執行期改它會 TypeError）；方向值不是 up／down、門檻值是 bool → 不准。第二批的 `test_r6_registration.py` 呼叫處同步改。測試 `test_mg_amendment_ok_has_no_caller_table` |

---

## 三、輕

| # | 做了什麼 |
|---|---|
| L1 | `proposed_status` 只用 status.py 四種：E9 過 → `live`、etf 恢復欄過 → `live`、E9 不過或最終無法判定 → `removed`、模擬實驗 E10 → `removed`、實際下單 E10 → `paper`。原來的 `promotion_review`、`live_half` 移到新欄位 `proposal`（另有 `e10_remove`、`e10_demote`、`e9_remove`），白話和網站用它分辨「可以開始談」和「半額恢復」；`status_row` 產生不在四類的值直接報錯。`etf_recovery` 沒過仍給 `removed`：3.3「`fail` → 建議移除」是通則，規格沒為恢復欄另寫例外；要改成「留在模擬」請分析師表態，我照改 |
| L2 | 白話的「新的 N 個月資料」「最近 N 個月」改從 `meta["window_months"]`、`meta["pf_window_months"]`（登記檔）帶；實際下單「退回模擬 6 個月」是 3.4 條文，照寫 |
| L3 | 事件帶 `thresholds`（status_row 從 meta 帶登記檔門檻） |
| L4 | `oc_trade_level`：pool 缺 `exit_date`、pool_open 缺 `mark_date`（新增，窗末估值日也查 cutoff）、窗缺 `end` → 報錯；`fresh_start_windows` 已平倉缺出場日 → 報錯 |
| L5 | 除了記 known_biases，`amendment_ok` 另加一條：`c6_rule` 不是 `u1_ratio` 時不准調高 `c6_mult`（literal 下基準為負時調高是改鬆）。測試 `test_l5_c6_mult_up_only_under_u1_ratio` |
| L6 | 沒改：`composite_nav` docstring 已寫 T0＝第一天，1 月 forward_io 呼叫前切到 T0；要加 t0 參數核對我可以補 |
| L7 | `e9_verdict` docstring 寫死：`days_since_end`＝T_end 之後已過交易日數、不含 T_end（T_end 隔天＝1）、≥ `undetermined_grace_days` → 最終 |

---

## 四、改壞測試（32 處沒抓到 → 逐一補）

| id | 新測試 | 自我改壞 |
|---|---|---|
| PF2 | `test_pf2_c5_exactly_threshold_passes`（PF＝11/10 剛好 1.1） | 抓到 |
| PF5 | `test_pf5_rolling_pf_exactly_pf_min_not_triggered`（PF 剛好 1.0） | 抓到 |
| DD4 | `test_dd4_peak_only_from_t0`（T0 前高點 2.0，前瞻只跌 10%） | 抓到 |
| LAG4 | `test_lag4_roll_exactly_minus_pp_not_triggered`（pp＝0.25、roll 剛好 −0.25，二進位精確） | 抓到 |
| HALF2 | `test_half2_bench_zero_branch_is_equivalent`（只釘行為） | **抓不到：等價改壞**。基準＝0 時打折分支是 `CAGR_s ≥ mult×0`、原分支是 `CAGR_s ≥ 0`，對任何輸入結果都一樣，沒有測試能區分 |
| E9a | `test_e9a_c3_exactly_30_passes` | 抓到 |
| E9b | `test_e9b_c3_does_not_count_open_at_end`（29 平倉＋1 未平倉） | 抓到 |
| E9c | `test_e9c_c7_exactly_p10_passes` | 抓到 |
| E9d | `test_e9d_c8_every_benchmark`（0050 過、comp 不過 → 不過） | 抓到 |
| E9i | `test_e9i_linked_undetermined_caps_core_satellite`（undetermined／pending 都封頂；自己不過仍優先） | 抓到 |
| E9n | `test_e9n_d11_reason_only_when_only_0050_fails`（兩基準都輸、或另有 C5 不過 → 不寫原因句） | 抓到 |
| STR1、STR3、STR8 | `test_direction_table_is_spec_4_2`（整張表＝4.2）、`test_amendment_each_direction`（11 個門檻各一組：往鬆被拒、往嚴准；含 lag_pp 0.15→0.20、dd_mult 1.5→2.0、min_trades 5→6、c4_tol、lag_months 調高） | 抓到 |
| STR7 | `test_amendment_threshold_field_delete_or_add_rejected` | 抓到 |
| LA1 | `test_la1_fresh_start_rejects_exit_after_cutoff`（另測出場日 None 報錯） | 抓到 |
| LA2 | `test_la2_fresh_start_rejects_bench_after_cutoff` | 抓到 |
| LA3 | `test_la3_u1_style_rejects_bench_after_cutoff` | 抓到 |
| LA9 | `test_la9_round_trips_ignore_fills_after_end` | 抓到 |
| SHA1 | `test_sha1_fills_enter_ledger_sha` | 抓到 |
| SHA4 | `test_sha4_price_rounded_to_1e_4_not_cents` | 抓到 |
| C2b | `test_c2b_undetermined_is_less_strict_than_fail`（含 `resolve_r_fix`） | 抓到 |
| RF2 | `test_rf2_commit_at_first_use_is_not_earlier` | 抓到 |
| REG1 | `test_reg1_registration_sha_full_compare`（前 16 碼相同、第 17 碼或最後一碼不同） | 抓到 |
| REG2 | `test_reg2_require_frozen_each_sha`（三個 sha 各自 null／缺鍵） | 抓到 |
| LIVE4 | `test_live4_run_at_equal_deadline_not_live` | 抓到 |
| EX1 | `test_ex1_d12_interval_must_be_fully_inside`（下端在內、上端在外） | 抓到 |
| RT1 | `test_rt1_buy_on_ex_date_gets_no_dividend` | 抓到 |
| OC1 | `test_oc1_each_target_reseeds`（同一 p 的結果和它在清單的位置無關） | 抓到 |
| OC2 | `test_oc2_h0_subtracts_edge`（H1＝100%、H0＝0%） | 抓到 |
| PROP1 | `test_prop1_no_proposal_until_final` | 抓到 |
| EV1 | 略（你說可接受） | — |

其他新測試：M-a～M-g、L1～L5、S1、S2 各見上兩節；`test_r6_registration.py` 加 `test_draft_sources_and_reconcile_readable_by_forward`（forward 讀得懂草稿的 sources、reconcile；etf 只認 twse）。

---

## 五、交易員判斷點（你不同意的兩項）

- **C10 沒資料 → undetermined**：收回，照 M-a 改成不過。理由：3.3 把 undetermined 限在 R 本身和 C4 第 2 步；C10 是網站帳戶的執行證據，D10 也說網站差異不進 E9 的無法判定，沒證據照 D7 精神算不過。
- **即時運行條件 2 截在窗末**：收回，照 M-c 改。理由：條件 2 只是晉升前置，不進 E9，延伸到窗後不會讓判定偷看；截在窗末反而讓 M2 情境和 QLD「另跑 60 日」永遠到不了，等於規則寫了做不到。

---

## 六、介面變動、第二批相容、要補的規格字

**介面變動（第一批內部；1 月 forward_io 照新介面接）**
- `e9_verdict(inputs, reg)`：`trades`、`exec` 不再採用（`trades` 直接拒收；`exec` 只核對），改收 `fills`、`divs`、`marks`、`exit_cost`；`track` 必填；回傳 `Verdict.exec`、`Verdict.dropped`。
- `amendment_ok(old_reg, new_reg)`（兩個參數）。
- `reconcile(..., reg, known_causes)`（容忍度、白名單從 reg）。
- `live_run_check(..., fixed_from, asof)`。
- `status_row` 的 meta 要帶 `window_months`、`pf_window_months`、`thresholds`；列多一欄 `proposal`。
- `oc_trade_level` 的 pool 要 `exit_date`、pool_open 要 `mark_date`。
- `ledger_sha` 雜湊值整體改變（HALF_UP、新比率欄位）；登記前還沒有任何正式 sha，沒有要追溯的值。

**第二批相容（第 5 項）**：`forward_replay.py` 不 import forward（閉包規則照舊）；第二批用到的 forward 介面是 `round_trips`、`ledger_sha`、`fingerprint`、`month_ends`、`excess_roll6`、`reg_sha_ok`、`load_registration`、`require_frozen`、`window`、`_e9_type`、`amendment_ok`、`DIRECTION_TABLE`。只有 `amendment_ok` 簽名改了，`test_r6_registration.py` 兩處呼叫已同步；`ledger_sha` 對重放器帳本（equity、cash、flow、n_pos 和成交欄）照算得出、可重現。`test_forward_replay.py`、`test_r6_registration.py`、`test_r6_e9_type.py` 50 個全過；`scripts/r6_registration.py draft` 重跑成功。

**規格要補的字（登記前、兩位簽；我沒改 docs/r6 的已簽檔）**
1. 2.1 `ledger_sha`：「比率欄位（unit_nav、peak、dd、exposure、bench_nav、excess_cum）到 1e-8；四捨五入一律 ROUND_HALF_UP」。
2. 4.1 `sources` 格式：`official_open`＝來源 id 清單（備援順序）或 `"unverifiable"`、`same_source`＝和模擬價同源的 id；`e9_type＝etf` 不算同源來源。**連帶後果請你表態**：草稿把 FinMind 標成同源（模擬價也來自 FinMind），所以 etf 退回後恢復的 C4 只有證交所開盤價算已驗，FinMind 備援不算（比 2.4 字面嚴）。
3. 4.1 加 `reconcile` 段（tol_daily 0.05%、整股 1 張／零股 1 股、三種已知原因）；它不在方向表裡，登記後照 4.2 不准改。
4. 5.1 `proposed_status` 只用四種狀態＋`proposal` 欄。
5. 6 節介面清單照上面更新。

---

## 七、自我驗證：改壞重做

做法：`/home/claude/wt-r6` 整個複製到 `/tmp/r6mut2`，每次只改 forward.py 一處、跑 `tests/test_forward.py`（不用 -x，數失敗幾個、看專屬測試有沒有失敗），改完還原。改壞清單和跑法在 `/tmp/r6mut2_tools/`（mutants.py、run.py、result.txt）。

結果：**54 處中 53 處抓到**；唯一沒抓到的是 HALF2（等價改壞，見第四節）。每處的專屬新測試都失敗。

| 組 | 改壞 | 結果 |
|---|---|---|
| S1 | 信任呼叫端 ExecCheck（原 bug）、tol 寫死 1%、is_new 固定 False、規則寫死 u1、信賴水準寫死 0.9、不查來源（任何 open_source 都算）、缺 sources 當可驗、不查同源 | 8／8 抓到 |
| S2 | round_trips 用 asof 當 end 且不丟窗外成交（原 bug）、E10 觸發不濾窗、C4 用窗外成交、窗外成交不記錄 | 4／4 抓到 |
| 指定重點 | STR1、STR3、STR8、E9d、LA9、SHA1、C2b、REG1 | 8／8 抓到（STR3 有 6 個測試失敗） |
| 其餘原 32 處 | PF2、PF5、DD4、LAG4、E9a、E9b、E9c、E9i、E9n、STR7、LA1、LA2、LA3、SHA4、RF2、REG2、LIVE4、EX1、RT1、OC1、OC2、PROP1 | 22／22 抓到；HALF2 等價、抓不到 |
| 中、輕 | M-a、M-b、M-c、M-d（白名單不查）、M-d2（白名單可登任意字）、M-e（比率欄不正規化）、M-e2（改回銀行家捨入）、M-g（方向表可改）、L1、L4、L5 | 11／11 抓到 |

---

## 八、測試結果

`PYTHONPATH=src python -m pytest tests -q --continue-on-collection-errors`：**535 passed、5 errors**（改前 465 passed；5 errors 照舊是缺 sqlalchemy／fastapi 的 test_chips、test_dashboard、test_paper_web、test_us_web、test_web）。
`tests/test_forward.py`：108 → 177 個（新增 52 個測試函式、參數化後 69 個案例；改寫 2 個舊 C4 測試改用原始成交）；`tests/test_r6_registration.py` 加 1 個。

簽核請求：S1、S2 已修並有測試；M-a、M-c 照你的意見改；請核第六節規格補字（特別是 etf 的 FinMind 同源後果）和 L1 的 etf 恢復欄不過給 `removed`。
