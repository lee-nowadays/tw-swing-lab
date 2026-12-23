# 第六輪：程式第 2 次審查 — 分析師 A（複審第一批修正＋審第二批）

對象：wt-r6 分支 r6-forward HEAD 7f77ef0（含 c5c4a05）。對照 spec-v3、spec-v3-addendum、A-codereview1、T-coderesponse1、U1 登記檔（wt-r4us `config/r4_u1_registration.json`）、adv3-spec-v4 2.3。
做法：讀 diff 和第二批全文；/tmp 腳本探測（只讀 wt-r6）；交易員改壞工具抽查；/tmp/r6mut3 複本自做 31 處改壞。wt-r6 沒改（只有原本未追蹤的草稿檔）。
測試：`PYTHONPATH=src python -m pytest tests -q --continue-on-collection-errors` → 535 passed、5 errors（缺 sqlalchemy／fastapi），和交易員回報相同。

---

## 一、嚴重（兩項都在 `r_lock` 裡，登記後再改要走 C2 兩版取嚴＋M3，必須登記前修）

**S3　台股成交的 `odd_lot` 標錯 → etf 退回後恢復欄的 C4 有換檔就「未驗」，最終被建議移除。**
`forward_replay._trade_rows` 寫 `"odd_lot": int(t.shares) % 1000`（整數，非 0 即真）；`forward.exec_check` 用 `bool(f["odd_lot"])` 判斷，整張＋零股混在同一筆的單**整筆**當零股，不進 C4 平均。引擎一筆 Trade 不拆整張／零股（只有 2020 前盤後零股才拆）。
探測：本機資料 2024-01-02～2026-12-16 跑「全部跟規則」帳戶，11 筆成交（00631L、0050）股數全不是 1000 的倍數 → 全被標零股 → M-b「只有零股成交」→ C4 unverified → E9 undetermined → 20 日後最終「建議移除」。etf 是規格說 12/31 就可能碰 E10 的那個，恢復欄的 C4 是「要過」，等於這欄只能 n＝0 才會過。另外 `t.shares` 是引擎持倉股數（還原價基準），零股部分應照 `Costs.real_odd(shares, price, factor)` 算實際股數。
改：重放器每筆記 `board_shares`、`odd_shares`（實際股數）或拆成兩列；`exec_check` 用整張部分（整張部分的開盤價可由證交所驗）；零股部分照 2.4 另報。加測試：4,800 股 00631L 一筆 → 4,000 股進 C4、800 股零股未驗。

**S4　設定快照可被繞過：`run_tw_replay` 的 `ctx_for_snapshot` 回呼可以不用傳進去的設定。**
`run_tw_replay` 把快照建好的 `cfg`、登記的 `fixes` 交給呼叫端回呼，回呼回傳的 `ctx_for` 用什麼設定，`_run_plans` 完全不核對（`ctx0.cfg.core_weight` 直接拿來用）。
探測：回呼裡改成 `max_positions=1`、`core_weight=0.5`、`Fixes()`（R5 修正全關）→ 照跑不報錯，breakout、core_satellite 的 `ledger_sha` 變了，`Ledger.meta["snapshot_sha256"]` 仍寫登記快照的 sha。回呼在 1 月的 `web/forward_io.py`，不在任何鎖裡；C2 新舊兩版都經同一個回呼 → `ledger_sha` 相同 → 抓不到。訊號歷史長度 600 也是呼叫端傳（`tw_ctx_for(..., 600, ...)`），登記檔 `replay.tw_window_days` 沒人讀。
改：回呼只准給資料（`panel_for(d)` 或價格／除權息表），`Context(panel, cfg, fixes)` 由重放器自己建；至少每天核 `ctx.cfg == cfg and ctx.fixes == fixes`、`window_days` 從登記檔讀。加測試：回呼換設定、換修正、換天數 → ReplayError。

---

## 二、複審第一批（A-codereview1）

| 項 | 結果 |
|---|---|
| S1 C4 綁登記檔 | **修好**。tol／rule／ci_level 從 reg；is_new 由 track；`sources` 缺 → 最多 undetermined；呼叫端 ExecCheck 只核對、不同就拒。同源排除、未指名來源算未驗都有測試。（S3 是另一個缺口：輸入欄位標錯。） |
| S2 窗外資料 | **修好**。成交、C4、E10 觸發只取 (T0, T_end]；`trades` 拒收；窗末未平倉照 T_end 收盤估值；`dropped` 有記。 |
| M-a C10 | 修好（要過時沒資料 → 不過）。 |
| M-b 只有零股 | 修好（unverified）；但見 S3，現在這條反而把正常換檔全吃掉。 |
| M-c 條件 2 延伸到 asof | 修好；QLD L0 在窗後條件 1 不適用，合理。 |
| M-d 白名單 | 修好（登記檔讀、只准三種子集、engine_unfixed 不准登）。 |
| M-e ledger_sha | 修好（比率欄 1e-8、HALF_UP、-0→0、非有限數拒絕）。殘留見輕 L-a。 |
| M-g 方向表 | 修好（唯讀、不收參數）。 |
| 輕 L1～L7 | L1、L2、L3、L4、L5、L7 有改；L6 未改可接受。 |

**新的中（第一批延伸）**
- **M-h　`e9_verdict` 仍信任呼叫端的其他判定輸入**：`e10_triggers` 給空清單 → C9 過；`p10` 不核 `distribution.dist_sha`；`c2`、`c10_ok`、`c11_unresolved`、`days_since_end` 都照收。和 S1 同一個道理：C9 應由 `e9_verdict` 自己呼叫 `e10_check`（輸入它已有）；p10 從分布結果檔讀並核 sha；`days_since_end` 由日曆算。改嚴方向，登記後改也只會兩版取嚴，但最好登記前一起改。

**對回應第六節兩件事**
1. **FinMind 視為同源 → etf 恢復欄 C4 只認證交所開盤價**：**同意**。模擬價本身就是 FinMind 開盤價加滑價，拿 FinMind 驗等於驗自己，d_exec 恆近 0；00631L、0050 都是上市，證交所日行情有開盤價，不會因此缺資料。規格 4.1 補 `sources` 格式那句；非 ETF 型（C4 只報告）用 FinMind 驗的筆數另列「同源」，別混進已驗。前提是 S3 先修，否則證交所也驗不到。
2. **etf 恢復欄沒過給 `removed`**：**同意**。adv3 2.3 寫「只有 E10 降級路徑期滿沒過才移除（共識原文）」。補兩點：白話要照 2.3「ETF 型的錢」第 3 點寫明那份 0050 留到 1 月檢討、不在移除當天賣；最終 undetermined（資料供應）也走 removed 時，白話寫「原因不是策略、由你決定」（現有句子可用）。

**M-e 規格 2.1 補句**：**同意** 1e-8 與 ROUND_HALF_UP，補句請寫完整：「比率欄位（unit_nav、peak、dd、exposure、每個基準的 bench_nav[b]、excess_cum[b]）到 1e-8；金額、價格、股數、比率一律 ROUND_HALF_UP（取浮點最短十進位表示再進位），−0 寫成 0，非有限數拒絕；sha 只含 R 原始輸出（帳本列、成交、除權息、沒成交的單）」。理由見 L-a。

---

## 三、審第二批（c5c4a05）

### 3.1 重放器有沒有偷看未來
- 美股 `exposure_replay`：`want[i]`＝cal[i] 收盤、cal[i+1] 用 `want[i-1]` 開盤成交；股利看前收持股；DTB3 取 `< d`；本金 DEXTAUS 取 ≤ T0。**沒偷看**。`run_us_replay` 每天 `data_for(d)` 只到 d，截止日外拒收。
- 台股：`tw_ctx_for` 只給 ≤ d 資料、超過 cutoff 拒收；開盤價取當天 Book（未還原＝原始）。**沒偷看**。
- 但**測試抓不到一天的偷看**：把 `run_us_replay` 的訊號整串提早一天（`want[1:]+want[-1:]`，用明天收盤決定明天開盤）測試全過（改壞 B4）。截斷不變性測試對這種位移天生無感（最後一個訊號用在窗外）。要補：`want[i] == vol_target(到 days[i] 的收盤).iloc[-1]`，且 days[i+1] 的成交對應 want[i] 的變化。

### 3.2 成本和 U1 登記
- QLD：手續費 0.25%、最低 US$15、滑價 0.05%（成交後加減）、換匯 0.1%（帳戶層級，期初）、股利預扣 30%、股利歸除息前一日收盤持股 → 和 U1 `costs.base`、`data.dividend_owner` 一致。空手 DTB3×70% 是 U1 qqq_200 慣例，照 spec 2.1。整股 floor 往下減到付得起，和 U1 `execution.shares` 同法。**一致**。
- 差異（要寫進 `deviations`）：U1 主版本是限價單＋交割天數，R 是 t+1 開盤直接成交（spec 2.1 已定）；U1 DTB3 缺值補 ^IRX、最多 5 個交易日，R 取前一筆、無上限（見判斷點 3）。
- 台股：登記成本和 `PAPER_COSTS` 逐字比對、引擎修正從登記讀。**一致**（S4 會讓這兩項被回呼繞過）。

### 3.3 快照能否被繞過
- `_snapshot` 核 sha、`config_from_snapshot` 不經 `StrategyConfig.load`、改 status.py 不改帳本有測試。**但台股可被回呼繞過（S4）**。美股訊號、檔位、BAND 都在重放器內，不能繞。
- **M-j　快照取的是「現在」的 strategy.json／status.py，不是 T0 的**：`build_draft`、`known_state_etf` 都 `StrategyConfig.load(config/strategy.json)`＋現行 `REMOVED_PATTERNS`。目前 T0 後只有 81440ff（12-19 00:59 台北，Actions「更新回測結果」）改了 `meta.backtest_at`，內容相同；但登記前任何改動（Actions 自動更新、使用者改狀態）都會被當成 T0 快照。改：從 T0 那個 commit（status.py 登記的 1ae71d3）讀兩個檔，或 `git diff 1ae71d3 -- config/strategy.json src/twswing/status.py` 只准 meta 有差，否則拒絕。

### 3.4 基底檢查能否被繞過（**M-i**）
1. `merge-base --is-ancestor` 只證明「歷史上有」57f7308、aa001b9，擋不住之後 `git revert`。改：在 r_lock.commit 的樹上檢查修正內容（例如 R5_FIXES 對應欄位、或跑漏息回歸測試）。
2. `seal` 不核 `r_lock／web_lock／judge_lock.files` 的 sha＝各自 commit 裡那個檔（`git show <commit>:<path>`）；登記檔可以記一個含修正的 commit、配另一棵樹的檔案 sha。
3. `seal` 不擋 `registered_at`、`known_market_cutoff.tw/us`、`forward_days_elapsed`、`web_lock.commit`、`judge_lock.commit` 為 null，也不檢查 `dist_sha／oc_sha／ref_ledger_sha` 此時必須是 null（4.3 第 1 步）。測試 `_final_reg` 留 `known_market_cutoff` 全 null 仍 seal 成功。
4. `REQUIRED_BASE` 少一個不會被任何測試抓到（改壞 C2）；釘死成兩個。

### 3.5 known_state 有沒有算到 T0 之後
**沒有**。`through` 寫死 2026-12-16、`through >= T0` 拒絕、prices.csv 超過就拒、除權息表截到 through；excess_roll6 用 11-30 與 m₆＝05-29；從高點跌幅只到 12-16。11 月就是登記時最後已收盤月，cutoff 月要求已滿足（若拖到 12-31 收盤後登記，cutoff 月變 12 月，要照規格「寫不能算的理由」，現有欄位可用）。

### 3.6 其他
- import 閉包：探針自己 import status.py、portfolios，閉包只會多不會少，可以；C2 是從 commit 重跑，閉包清單只是紀錄。
- `amendment_ok` 對 `config_snapshot`、`sources`、`reconcile`、`replay` 都走「其餘不准改」，正確（QLD 第二來源登記後不能再指名，見判斷點 7）。

---

## 四、交易員判斷點

| 判斷 | 表態 |
|---|---|
| R 不 import us_daily，逐字抄 vol_target／band_trend＋AST 核對 | 同意。us_daily 之後改了只讓測試失敗、R 不變，這是要的 |
| QLD 整股 | 同意（U1 主版本也是整股 floor）；寫進 deviations（相對 U1 qqq_200 可分割）。補「付不起時往下減」的測試（改壞 B11 沒抓到） |
| DTB3 缺值用前一筆 | 有條件同意：照 U1 `rf_fallback.max_gap_trading_days`＝5 設上限，超過 → DataMissing；`rf_y` 整條空現在是靜默不計息，要報錯 |
| 訊號歷史長度：台股 600 日曆天 | 同意數值（＝web/daily.py WINDOW_DAYS）；但要由重放器從登記檔 `replay.tw_window_days` 讀，不是呼叫端傳（S4） |
| 訊號歷史長度：美股 760 日曆天 | 同意（＝us_daily KEEP_DAYS，在快照裡）。vol_target 量化成 0.25 的倍數，「跨一格才換」實際上沒有路徑依賴；band_trend 只在帶內有，影響可忽略（改壞 B13 近等價） |
| 快照鎖全部設定 | 同意設計；目前台股可繞過（S4），另建議核 `lock_keys` 等於全部欄位 |
| 另加 qqq_200ma 重放 | 同意（規格 1 節有它；同一支重放器、U1 base 整股，比 U1 qqq_200 基準的 0.05%／可分割更貼近真錢）；寫進 deviations |
| 第二來源填 unverifiable | 同意（D8 預設）。提醒：登記後 `sources` 屬「不准改」，QLD／qqq_200ma 要指名來源只能在登記前 |
| 草稿 t_end 照 6 個月 | 同意（D1 未答；`t_end_if_d1` 只記錄、`window()` 不讀） |
| 登記分支寫死 r6-forward | 同意 |
| QLD 重放器 commit 用 `seal --qld-commit` 傳入 | 部分同意：只核「該 commit 有 `def exposure_replay(` 字樣」，意義不大；真正要核的是 r_lock.commit 裡的 forward_replay.py sha＝登記的 sha（M-i 第 2 點），有了它這個參數可省 |
| 台股整合測試用合成個股 | 同意（本機沒有個股）；1 月真資料由 `ref_ledger_sha` 補 |
| QLD 的 E4 沒另寫函式 | 有條件同意：用 `UsCosts` 換值即可；但 E4（每邊 0.2%）、site 兩組成本現在就寫進登記檔（目前只有 base），否則報告用哪組成本是事後選 |

---

## 五、改壞測試

### 5.1 抽查交易員的工具（/tmp/r6mut2_tools，改指 /tmp/r6mut3 重跑）
抽 12 處（S1 三處、S2 三處、STR3、E9d、SHA1、M-b、M-c、L1）：**12／12 抓到**，和 result.txt 一致。HALF2 等價：基準＝0 時兩分支都是 `CAGR_s ≥ 0`，確認等價。

### 5.2 自做 31 處（/tmp/r6mut3；工具 /tmp/a6s/mut/）：22 抓到、9 沒抓到

| id | 檔 | 改壞 | 結果 |
|---|---|---|---|
| A1 | forward | `_in_window` 含 T0 當天 | 沒抓到（R 在 T0 沒有成交、觸發，近等價） |
| A2 | forward | T_end 當天成交被丟（`<` 取代 `<=`） | **沒抓到** |
| A3 | forward | etf 型不排除同源來源 | 抓到 |
| A4 | forward | M-b 條件 `odd > 1` | **沒抓到**（邊界：只有 1 筆零股） |
| A5 | forward | 條件 1 一律適用（QLD 窗後 L0） | 抓到 |
| A6 | forward | 修正版上線當天不算 | 抓到 |
| A7 | forward | −0 不正規化 | 抓到 |
| A8 | forward | 比率欄 1e-6 | 抓到 |
| A9 | forward | 非 etf_type 也准走恢復欄 | 抓到 |
| A10 | forward | 不核 window 屬於哪個實驗 | **沒抓到** |
| B1 | replay | 用當天訊號當天開盤成交 | 抓到 |
| B2 | replay | 股利不預扣 | 抓到 |
| B3 | replay | DTB3 取 ≤ d | 抓到 |
| B4 | replay | 訊號整串提早一天（偷看明天收盤） | **沒抓到** |
| B5 | replay | 買進不加滑價 | 抓到 |
| B6 | replay | 沒有最低手續費 | 抓到 |
| B7 | replay | 不核台股成本 | 抓到 |
| B8 | replay | 不核快照 sha | 抓到 |
| B9 | replay | ctx_for 不擋截止日後 | 抓到 |
| B10 | replay | 不核 BAND | 抓到 |
| B11 | replay | 整股買進不往下減到付得起 | **沒抓到** |
| B12 | replay | odd_lot 一律 0 | **沒抓到**（且原值本身錯，S3） |
| B13 | replay | 不截美股訊號歷史 | 沒抓到（近等價，見判斷點） |
| B14 | replay | 不核 T0 | 抓到 |
| B15 | replay | 本金匯率用 T0 之後 | 抓到 |
| C1 | 登記 | 不核 commit 在 r6-forward | 抓到 |
| C2 | 登記 | REQUIRED_BASE 只剩 57f7308 | **沒抓到** |
| C3 | 登記 | known_state 不擋 through ≥ T0 | 抓到 |
| C4 | 登記 | 不核 qld_replayer_commit 一致 | 抓到 |
| C5 | 登記 | 不核目前分支 | 抓到 |
| C6 | 登記 | 不核 QLD commit 有重放器 | 抓到 |

要補測試：B4（最重要）、B11、B12（隨 S3）、C2、A2、A10；A4 補一個剛好 1 筆零股的案例。

---

## 六、輕
- L-a　`ledger_sha`：2.4 每筆成交的浮點欄 `slip_model`、`d_exec`、`gap` 不在正規化表，加進成交列就報錯（R 目前不輸出，forward_io 加欄時會撞）；規格補句寫明 sha 範圍（見二）。`bench_nav[b]`／`bench_nav:b` 的欄名格式寫進規格。
- L-b　`open_source` 由呼叫端標，標錯無從查；1 月 forward_io 取價時一併記來源檔 sha。
- L-c　非 ETF 型 C4 報告用 FinMind（同源）算已驗，報告要分來源列。
- L-d　`_snapshot` 不核 `lock_keys` 涵蓋重放實際讀的全部欄位（整個登記檔有 sha 鎖，所以只是防呆）。

---

## 七、簽核前要做
1. S3、S4 修好並各加測試；B4、B11、C2、A2、A10 補測試。
2. M-h、M-i、M-j 改完（都在登記前；M-i、M-j 直接關係到登記可信度）。
3. DTB3 上限、E4／site 成本進登記檔、deviations 補三條（t+1 開盤成交、整股、qqq_200ma 成本）。
4. 規格補句：2.1（M-e 完整版）、4.1（sources 格式、reconcile 段、replay 段）、5.1、6 節介面。

簽核：不同意（2 項嚴重）
