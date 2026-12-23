# 第六輪：程式第 2 次審查回應 — 交易員（回應 A-codereview2）

對象：wt-r6 分支 r6-forward（HEAD 7f77ef0）工作樹，改動已 `git add`、**沒 commit**。
改的檔：`src/twswing/forward.py`、`src/twswing/forward_replay.py`、`scripts/r6_registration.py`、`scripts/r6_closure_probe.py`、
`tests/test_forward.py`、`tests/test_forward_replay.py`、`tests/test_r6_registration.py`。
草稿 `config/r6_registration.draft.json` 用腳本重產（照舊不 add）。規格補句寫在 `review/r6/spec-v3-addendum.md` 末節，**標待分析師簽**；
docs/r6 那份還沒動（一動 `spec_sha256` 就變，簽完再同步）。
測試：`PYTHONPATH=src python -m pytest tests -q --continue-on-collection-errors` → **585 passed、5 errors**（改前 535 passed；5 errors 照舊是缺 sqlalchemy／fastapi）。

---

## 一、嚴重

### S3　台股成交的零股判定（已修）

- 重放器 `_trade_rows` 不再寫 `odd_lot＝股數 % 1000`。新函式 `forward_replay.board_odd(shares, price, factor)` 照 `Costs.real_odd` 算**實際股數**，拆成 `board_shares`（整張部分）、`odd_shares`（零股部分）；factor 用成交當天 Book 的 `real_factor`（當天實際價 ÷ 還原價）。美股成交 `board_shares`＝股數、`odd_shares`＝0。
- `forward.exec_check` 改用新函式 `lot_split(f)`：有整張部分的筆（含整張＋零股混合單）進 n，`official_open` 是整張開盤價；有零股部分的另數 `odd_lot`，混合單的零股開盤價另給 `official_open_odd`，沒給算零股未驗。舊格式 `odd_lot` 只收 True／False；給整數（S3 的錯法）→ `ForwardError`。`reconcile` 的股數容忍度也改用 `lot_split`（混合單用零股的 1 股）。
- `ledger_sha` 正規化表加 `board_shares`、`odd_shares`（股數）。
- 原情境重現：本機資料 2024-01-02～2026-12-16 跑「全部跟規則」帳戶，11 筆成交（00631L、0050）全是整張＋零股混合（例：2024-01-03 00631L 6,759 股＝6,000＋759）。修正後 `exec_check` 對 11 筆：n＝11、n_v＝11、odd_lot＝11，**pass**（不再 unverified）。
- 測試：`test_s3_board_odd_uses_real_shares`（4,800 → 4,000＋800；factor 0.5 → 9,000＋600）、`test_s3_mixed_fill_board_part_goes_into_c4`（分析師要的 4,800 股案例：4,000 股進 C4、800 股零股未驗；整數 odd_lot 被拒）、`test_s3_local_etf_account_c4_not_unverified`（上面原情境）、`test_s3_lot_split_formats`、`test_s3_mixed_fills_in_e9_etf_recovery`（走完整 e9_verdict 恢復欄，C4 過）、`test_reconcile_mixed_fill_uses_odd_tolerance`。

### S4　重放器不信任回呼（已修）

- `run_tw_replay(reg, data: TwData, days, ...)`：呼叫端只給資料（`TwData`：日K、除權息、法人、營收、個股表、截止日），**不收回呼**（給 callable → `ReplayError「不收回呼」`）。設定由快照直建、引擎修正讀 `experiments[id].engine_fixes`、歷史長度讀 `replay.tw_window_days`（新函式 `tw_window_days`，缺或不是正整數 → 拒絕）、(T0, 最後一天] 的除權息也由重放器自己切（原本的 `actions` 參數拿掉）。
- 每天的 Context 再核一次（`_ctx_ok`）：`ctx.cfg` 要是重放器建的那個、`ctx.fixes` 要等於登記的、資料範圍最後一天＝d 且最早不早於 d−window_days；不同 → `ReplayError`。帳本 meta 記 `engine_fixes`、`window_days`。
- 美股：`replay.us_signal_window_days` 要等於快照的 `signal_window_days`；美股帳本 meta 也記 `snapshot_sha256`（C2 要用）。
- `run_replay` 介面跟著改（`tw_data=`，拿掉 `tw_ctx_for_snapshot`、`tw_actions`）；1 月 `forward_io` 照新介面接。
- 分析師的 `/tmp/a6s/bypass.py` 現在 honest、evil 兩條都報 `ReplayError（只收資料，不收回呼）`。
- 附帶發現：探測裡的 `Fixes()` 其實是**全開**（engine.py：`Fixes()`＝R5 全開，全關是 `LEGACY_FIXES`），所以那次 sha 變只來自 max_positions／core_weight。測試改用 `LEGACY_FIXES` 做「修正全關」。
- 測試：`test_s4_refuses_callback`（照分析師的寫法：max_positions＝1、core_weight＝0.5、修正全關）、`test_s4_context_with_other_settings_refused[cfg|fixes|window]`（就算有人把建 Context 的函式換掉，每天核對也擋下）、`test_s4_window_days_and_fixes_from_registration`（登記 300 → 實際用 300；None、0、"600"、True、整段缺都拒絕）、`test_s4_engine_fixes_change_changes_ledger_through_registration_only`。

---

## 二、中

| # | 做了什麼 |
|---|---|
| **M-h** | `e9_verdict` 改收原始資料自己算，呼叫端給的值只核對（不同 → `ForwardError`）：<br>• **window**：由 `calendar`（新必填）和登記檔重算；給了別的實驗的、或範圍不同的 → 拒收。<br>• **days_since_end**：新函式 `days_after(calendar, T_end, asof)`；日曆沒到 asof → DataMissing。<br>• **C2**：新函式 `c2_from_ledgers`：收兩版 R 帳本 `ledgers={locked, current}`（Ledger 或 {rows, fills, snapshot_sha256}），自己算兩個 `ledger_sha`，快照 sha 對登記 `config_snapshot[id].sha256`；locked 用的快照不是登記的 → broken。<br>• **dist_sha／p10**：新函式 `dist_entry`：收分布結果檔原始 bytes，sha256 要等於登記 `dist_sha`，p10、mdd_bt 從檔裡讀。格式寫進增補。<br>• **E10 觸發（C9）**：自己呼叫 `e10_check`（月底由新函式 `complete_month_ends` 從日曆算、日曆尾端沒結束的月不算；asof＝T_end；mdd_bt 來自分布檔）；呼叫端給的窗內觸發和重算不同 → 拒收（給空清單蓋不掉、給假的加不進）。<br>• **C10**：新函式 `c10_signals_followed`：R 窗內每筆成交（日、股、方向）和沒成交的單（日、股）在網站帳戶同日有同股同方向的單或原因碼才算有對應。沒給網站資料 → C10 沒證據（要過時不過），而且不收單獨一個 `c10_ok`。<br>• **C11**：新函式 `c11_unresolved_events`：事件檔＋登記 `c11.error_kinds`（無預設；草稿＝data_gap、data_revised、missing_action_suspect、reconcile_mismatch），屬於這個實驗或 "all"、在 (T0, T_end]、沒被後來的事件 supersedes → 未解決。沒給事件檔 → 沒證據，不收單獨的清單。<br>**不能在 e9_verdict 重算、寫明理由**：nav／fills 本身（R 帳本；是不是鎖定版由 C2 管）、official_open（第二來源，只能核來源 id）、網站帳戶成交（資料庫，1 月 forward_io 讀）、實際下單的 T0 前歷史淨值（要整段 R 重放資料；實際下單走完整 E9 時沒給 → 拒絕判定，不默默不算 lag (b)）、dd_limit_live（account_policy 的 D_i，2 個以上實際下單時要給）。這些都寫進 docstring 和增補。 |
| **M-i** | 1. **擋 revert**：新函式 `fixes_present`：57f7308、aa001b9 照時間排、要在同一條線上，兩個 commit 對自己改過的 src／tests 檔的合併 diff，在 r_lock.commit 的樹上 `git apply --cached --check -R`（暫存 index，不動 repo 的 index）；revert 或手動改回 → 套不上 → 拒絕。祖先關係照舊也要。這個 repo 的 HEAD 核過。<br>2. **鎖檔 sha＝commit 裡的檔**：新函式 `lock_files_ok`（`git show <commit>:<path>` 算 sha），r_lock、web_lock、judge_lock 三份都核；web／judge 的 commit 也要在 r6-forward 上。<br>3. **QLD 重放器**：拿掉 `--qld-commit` 參數和 `base_check.qld_replayer_commit`；改成 r_lock.files 一定要有 `src/twswing/forward_replay.py`，而且 sha＝r_lock.commit 裡那個檔（上一點）。<br>4. **seal 欄位**：新函式 `seal_content_errors`：`registered_at`（含時區）、`known_market_cutoff.tw／us`、`forward_days_elapsed.tw／us`（非負整數）、三份鎖的 commit 任一 null → 拒絕；`dist_sha`、`oc_sha`、`ref_ledger_sha` 不是 null → 拒絕。<br>5. `REQUIRED_BASE` 釘死（改壞 C2）。 |
| **M-j** | 新函式 `t0_snapshot(repo, T0_COMMIT)`：從 `1ae71d3`（status.py 登記 T0 那個 commit）`git show` 出 `config/strategy.json`、`src/twswing/status.py`；移除清單用 AST `literal_eval` 讀（不執行舊程式）；`config_from_json_text` 照 `StrategyConfig.load` 同一套讀法但用 T0 的移除清單。`build_draft`、`known_state_etf` 都改用它。草稿新增 `config_snapshot_source`（commit、兩檔 sha、和工作區比對）。**比對結果：T0 前後內容相同**——strategy.json 只差 `meta.backtest_at`（81440ff「更新回測結果」），status.py 移除清單相同，快照值一樣；草稿 note 照寫。 |

---

## 三、判斷點的條件

| 條件 | 做了什麼 |
|---|---|
| DTB3 缺值最多 5 個交易日、整條空報錯 | 新函式 `rf_lookup`（`exposure_replay` 用）：取日期 < d 最新一筆有值的；沿用那筆和 d 之間缺的交易日數 > `rf_max_gap_trading_days` → `RfGap`；整條沒有值 → `RfGap`（不再靜默不計息）。上限從登記 `experiments[美股].rf_max_gap_trading_days`（＝5）讀，缺 → 拒絕。和 U1 對照的測試照舊（max_gap＝None 只給對照用） |
| E4、site 成本寫進登記 | 美股實驗加 `costs_report_only`：`e4`（0.002、無最低、無滑價、換匯 0.1%）、`site`（U1 costs.site：0.0005、無最低、無滑價）；新函式 `us_report_costs` 讀（只准 e4、site 兩組）。判定照舊用 `costs`（U1 base） |
| deviations | 加四條：t+1 原始開盤直接成交（vs U1 限價＋交割）、QLD 整股（vs U1 qqq_200 可分割）、另加 qqq_200ma 重放（U1 base、整股 vs U1 qqq_200 基準 0.05%／可分割）、DTB3 上限 5 天不補 ^IRX（vs U1 rf_fallback） |
| etf 恢復欄沒過的白話 | `status_row` 帶 `recovery`；恢復欄 fail → 「…照共識建議移除。那份 0050 留到 1 月檢討、不在移除當天賣。」；最終 undetermined（建議移除）→ 原有「原因不是策略本身；要不要移除由你決定」後面也加同一句 |
| 2.1 ledger_sha 補句 | 照分析師五點寫進 `review/r6/spec-v3-addendum.md`（待簽）；成交欄 `slip_model`、`d_exec`、`gap` 加進比率欄位（1e-8），`board_shares`、`odd_shares` 加進股數欄位；欄名格式 `bench_nav[b]`／`bench_nav:b` 也寫了 |

另外寫進增補待簽的（都是這次程式需要的規格文字）：2.4 整張／零股拆開、R 只收資料、DTB3 上限、4.1 新欄位（costs_report_only、rf_max_gap_trading_days、replay、config_snapshot_source、c11、base_check）、4.4 seal 條件、M-j 快照來源、M-h 的 e9_verdict 輸入與分布結果檔格式。

---

## 四、9 處沒抓到的改壞

| id | 處理 | 新測試 |
|---|---|---|
| **B4**（訊號整串提早一天） | 補 | `test_b4_us_signal_uses_only_close_up_to_that_day`：250 天每天用「只到 days[i] 收盤、760 日曆天」獨立算 vol_target，要等於帳本的 want[i]；每筆成交的 signal_date＝前一天、比例＝want[前一天]、只在比例改變的隔天成交 |
| A2（T_end 當天成交被丟） | 補 | `test_a2_fill_on_t_end_counts`（第 30 筆在 T_end 賣 → C3＝30 過） |
| A4（剛好 1 筆零股） | 補 | `test_a4_exactly_one_odd_fill_only_is_unverified` |
| A10（不核 window 屬於哪個實驗） | 補（另加 M-h 重算 window 第二道） | `test_a10_window_of_other_experiment_refused` |
| B11（付不起不往下減） | 補 | `test_b11_whole_share_buy_reduces_until_affordable`（10,015 美元：floor 給 100 股、加手續費付不起 → 99 股、現金不為負） |
| B12（odd_lot 一律 0） | 欄位已換掉（S3），改用 S3 的測試 | S3 那組；對應改壞 S3a～S3e 全抓到 |
| C2（REQUIRED_BASE 少一個） | 補 | `test_c2_required_base_pinned`（釘死兩個、都解析得到完整 sha） |
| A1、B13 | 近等價，照分析師判斷不補 | — |

---

## 五、自我改壞（/tmp/r6mut4 複本；工具 /tmp/r6mut4_tools/，結果 result_round1.txt、result_round2.txt）

做法：一次改一處，跑對應的測試檔（`pytest -x`），測試失敗＝抓到；改完還原。共 51 處。

**第一輪：47／51 抓到。** 沒抓到 4 處，補測試後第二輪重跑（連同 C2、M-i revert）**全部抓到**：
- A10、Mh8：行為等價（第一道檢查拿掉後，第二道檢查照樣拒收），測試原本只核「有拒收」；改成核拒收原因的訊息後抓到。
- Mi8（r_lock.files 不含重放器但非空時不擋）：補「files 只有 forward.py」案例。
- Mj2（T0 移除清單沒真的濾掉快照）：補 `test_mj_t0_removed_list_filters_snapshot`。

| 組 | 改壞 | 結果 |
|---|---|---|
| S3 | S3a 整筆都當零股（＝舊錯法）、S3b 混合單只算零股、S3c 收整數 odd_lot、S3d 不換實際股數、S3e 對帳用舊旗標 | 5／5 抓到（S3a 另單獨跑原情境測試 `test_s3_local_etf_account_c4_not_unverified` 也失敗） |
| S4 | S4a 收回呼、S4b 不核設定、S4c 不核修正、S4d 不核歷史長度、S4e 歷史長度寫死 600、S4f 修正不從登記讀 | 6／6 抓到 |
| 分析師點名 | B4、B11、C2、A2、A4、A10（＋A10b 拿掉重算核對） | 第一輪 6／7（A10 見上），第二輪 7／7 |
| M-i | **Mi1 不核修正內容（revert 情境）**、Mi2 不核鎖檔 sha、Mi3 seal 不核 web／judge 鎖檔、Mi4 registered_at、Mi5 known_market_cutoff、Mi6 dist_sha 非 null、Mi7 鎖 commit null、Mi8 重放器不在 files | 第一輪 7／8，第二輪 8／8 |
| M-j | Mj1 快照讀工作區的檔、Mj2 不用 T0 移除清單濾 | 第一輪 1／2，第二輪 2／2 |
| M-h | Mh1 不核 dist_sha、Mh2 採用給的 p10、Mh3 不核給的觸發、Mh4 C9 用給的觸發、Mh5 採用給的 C2、Mh6 不核 locked 快照、Mh7 不核 days_since_end、Mh8 收單獨 c10_ok、Mh9 不核給的 c10_ok、Mh10 不看 supersedes、Mh11 錯誤種類寫死、Mh12 未結束月算月底、Mh13 實際下單不要歷史、Mh14 不核給的 c11 | 第一輪 13／14，第二輪 14／14 |
| 其他 | R1 不擋 DTB3 缺太久、R2 整條空不報錯、R3 上限不從登記讀、R4 上限差一、E1 report 成本收雜項、P1／P2 恢復欄白話少那句、L1 成交比率欄不在正規化表 | 8／8 抓到 |

M-i revert 情境另有直接測試 `test_mi_check_base_refuses_revert_of_fix`：暫存 repo 裡 `git revert` 修正 2 → 祖先關係還在（舊檢查會過）但新檢查拒絕；手動改回舊內容也拒絕；再改回修正版又過。seal 的 18 種破壞（含 revert）見 `test_seal_refuses_and_writes_nothing`。

---

## 六、沒做、或要說明的

- 輕 L-b（open_source 記來源檔 sha）、L-c（非 ETF 型 C4 報告分來源列）、L-d（lock_keys 涵蓋全部欄位）這次沒動，1 月 forward_io 接線時一起做。
- 草稿重產後 `known_state` 的 etf 規則 `excess_roll6(2026-11-30)`＝−22.0pp（規則 −28.9%、0050 −6.9%），和 A-review1 粗估一致；重放邏輯這次只多了成交欄位、快照內容不變，所以數字不受影響。
- `forward_replay.py` 改了 → r_lock 草稿的檔案 sha 跟著變（草稿重產已反映）。
- `Fixes()` 是全開這點，建議分析師之後探測時改用 `LEGACY_FIXES`。

## 七、要分析師簽的新增規格文字

`review/r6/spec-v3-addendum.md` 末節「A-codereview2 回應的增補」：2.1 ledger_sha 補句（五點＋成交比率欄、股數欄、欄名格式）、2.4 整張／零股拆開、R 只收資料、DTB3 上限 5 天、4.1 新欄位（costs_report_only、rf_max_gap_trading_days、replay、config_snapshot_source、c11、base_check）、4.4 seal 條件、M-j 快照取自 T0 commit、M-h e9_verdict 輸入和分布結果檔格式。簽完再同步到 docs/r6/spec-v3-addendum.md（spec_sha256 會變）。
