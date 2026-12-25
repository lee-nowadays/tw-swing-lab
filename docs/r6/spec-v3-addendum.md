# spec-v3 增補（依 A-review3 簽核條件）

寫 A-review3 第四節 M1、M2、M3、程式審查（A-codereview1～5）和「登記前更新」改了 spec-v3 哪裡；其餘條文照 spec-v3。登記 commit 前生效。

前兩部分兩個 AI 審查角色（交易員、分析師）都簽了（最後一次：`archive/research-2026-12/docs/r6-review/A-codereview5.md`「addendum 全部條文兩位已簽」）。
第三部分「登記前更新」是 2026-12-25 寫的，由另一個沒參與的 AI 核對過，再給使用者看。

---

## M1　R 不經 `StrategyConfig.load` 的移除清單（改 2.1、2.3、9）

- **2.1 R 第一句後加**：R 包裝用 `config_snapshot[id]` **直接建** `StrategyConfig`（`config_from_snapshot()`），**不經** `StrategyConfig.load` 的 `is_removed_pattern` 濾除；status.py `REMOVED_PATTERNS` 在 T0 的值凍結進快照。之後 status.py 加減移除清單不改 R。
- **2.3 C2 判法加一條測試**：把 breakout 加進 `REMOVED_PATTERNS` 後重跑 R，`ledger_sha` 不變。
- **9 known_biases 那句改成**：「status.py 在 R 的 import 閉包內，但 R 不讀它的移除清單（快照直建）；改狀態不影響 R 由 `ledger_sha` 重跑驗證。」

## M2　修正版上線前的即時運行與對帳（改 2.3 末段）

2.3 末段「沒合併 → …即時運行前置條件要等換上後才開始累計」改成：

> 沒合併 → 2.2 條件 1 照算（準時算完就算即時）；條件 2 的連續 60 個交易日只能從網站跑修正版那天起算。網站跑未修正引擎造成的對帳差異**不得**列為 2.2 的已知原因排除。

## M3　修 R 的錯：事前寫死的分類（改 2.3、3.3；新增函式 `r_fix_ok`）

`r_lock` 檔案的修改要算「修 R 的錯」（合格），必須同時滿足：

1. 附一個**只用合成資料或 T0 前資料**的測試；
2. 該測試在鎖定版（舊）**失敗**、修正版（新）**通過**；
3. 修正 commit 時間**早於**第一次用到那段前瞻帳本的判定（判定還沒用過那段 → 視為早於）。

- **合格** → 那段期間 E9 `undetermined` 直到修正版跑完，再**照修正版判**；報告標「程式修正後才判」。
- **不合格** → 照 2.3 新舊兩版都報、**取較嚴**；不准事後兩位簽例外。
- 3.3 `undetermined` 的「R 程式錯待修」只指上面合格的情形；2.3「除非兩位簽並寫 known_biases」對 `r_lock` 修改**不適用**（`judge_lock`、資料修正照舊）。
- 6.2 加：`r_fix_ok(test_result_old, test_result_new, commit_time, first_use_time, test_data_through, t0)`＋測試。

---

## 程式審查（A-codereview1～5）的增補（兩位已簽，A-codereview5；2026-12-25 才同步進這個檔）

### 2.1 `ledger_sha` 補句（M-e 完整版，照 A-codereview2 第二節列的五點）

> 正規化：比率欄位（`unit_nav`、`peak`、`dd`、`exposure`、每個基準的 `bench_nav[b]`、`excess_cum[b]`）到 1e-8；
> 金額、價格、股數、比率一律 ROUND_HALF_UP（取浮點最短十進位表示再進位）；−0 寫成 0；非有限數拒絕；
> sha 只含 R 原始輸出（帳本列、成交、除權息、沒成交的單）。

另加（L-a）：
- 每筆成交的浮點欄 `slip_model`、`d_exec`、`gap` 列入比率欄位（1e-8）；`board_shares`、`odd_shares` 列入股數欄位（整數）。
- 每個基準一欄的欄名格式：`bench_nav[b]`、`excess_cum[b]`（也收 `bench_nav:b`、`excess_cum:b`），b 是基準代號（0050、comp、QQQ）。

### 2.4 成交欄：整張、零股拆開（S3）

> 每筆台股成交記 `board_shares`（整張部分實際股數）、`odd_shares`（零股部分實際股數；照 `Costs.real_odd`，
> 用成交當天實際價 ÷ 還原價換成實際股數）。C4 的 n＝有整張部分的成交筆數（整張加零股混合單算 1 筆、`official_open`
> 是整張開盤價）；零股部分另報（混合單的零股開盤價另給 `official_open_odd`，沒有 → 零股未驗）。不再用「股數 % 1000 非 0」
> 把整筆當零股。美股成交 `board_shares`＝股數、`odd_shares`＝0。

### 2.1／6 R 的輸入只有資料（S4）

> 台股 R 只收資料（日K、除權息、法人、營收、個股表、截止日）；設定由 `config_snapshot` 直建、引擎修正讀
> `experiments[id].engine_fixes`、訊號歷史長度讀 `replay.tw_window_days`、除權息入帳範圍 (T0, 最後一天] 都由
> 重放器決定；每天的 Context 再核設定、修正、資料範圍，不同 → 拒絕重放。美股 `replay.us_signal_window_days`
> 要等於快照的 `signal_window_days`。`days`＝資料裡 [T0, 最後一天] 的交易日（TAIEX 有日K的日子；少一天、多一天、順序不對
> → 拒絕重放）；日K 要涵蓋 T0−`tw_window_days`（容第一個交易日：最早一筆和 T0−`tw_window_days` 之間只能隔週末），
> 不足 → 拒絕重放（M-k，A-codereview3 加句）。

### 2.1 美股空手現金利率（判斷點 3）

> DTB3 缺值沿用前一筆有值的，沿用那筆和當天之間最多缺 `experiments[id].rf_max_gap_trading_days`（＝5，U1
> `rf_fallback.max_gap_trading_days`）個交易日；超過或整條沒有值 → 拒絕重放（不靜默不計息）。R 不另下載 ^IRX（記 deviations）。

### 4.1 登記檔新增欄位

| 欄位 | 內容 |
|---|---|
| `experiments[qld_vol／qqq_200ma].costs_report_only` | `e4`（每邊 0.2%：手續費率 0.002、無最低、不另加滑價、換匯 0.1%）、`site`（U1 `costs.site`：0.0005、無最低、無滑價）；只報告，判定用 `costs`（U1 base）；登記時寫死 |
| `experiments[美股].rf_max_gap_trading_days` | 5 |
| `replay` | `tw_window_days`＝600、`us_signal_window_days`＝760（重放器自己讀） |
| `config_snapshot_source` | 快照取自的 T0 commit（status.py 登記 T0 那個，1ae71d3）、兩個檔在那個 commit 的 sha256、和登記時工作區比對結果 |
| `c11`（A-codereview3 S5 改寫；A-codereview4 S6 上限規則、M-m、M-n 加入） | **錯誤種類** `error_kinds`＝`data_gap`、`missing_action_suspect`、`replay_error`，程式核「剛好是這三種」（多列、少列都拒絕）。**不算**：`reconcile_mismatch`（2.2、D10：對帳差異只是作業事件、晉升前置條件）；對帳差異追查出是 **R 本身**錯（附一個在鎖定版失敗的測試）才另記 `replay_error`，指向那筆 `reconcile_mismatch`。`data_revised` 也不算（月結 `ledger_sha` 變了照 2.3 兩版判定取較嚴）。**已解決**＝事件檔有一筆 `error_resolved`（`values.resolves`＝原 `event_id`、`reason`、`evidence`；`dedup_key`＝(strategy, error_resolved, 原 event_id)），只由程式依下列條件產生、不准手動寫（`new_events` 收到 → 拒絕）：`data_gap`→`nav_filled`（判定用的 R 淨值那天有值）；`missing_action_suspect`→`action_present`（R 帳本除權息有那天那支）或 `confirmed_none`（`c11.action_sources`＝twse、finmind 兩個**不同**來源都查過沒有）；`replay_error`→`r_fixed`（修正照 M3 `r_fix_ok` 合格；不合格照 M3 兩版取較嚴，這筆不算解決）。判定時用核過 C2 的那本帳（M-l）重核每筆 `error_resolved`，不成立 → 拒絕判定。同鍵更正（`supersedes`）只是換成新版那筆，新版照樣要解決。**未解決**的錯誤事件是 R 本身的問題 → C11 記「無法判定」，E9 `undetermined`、原因寫「不是策略本身」（3.3：undetermined 只來自 R 本身）；T_end 後 20 個交易日仍未解決照 3.3「建議移除、原因不是策略本身、由你決定」。沒有事件檔 → C11 不過（D7）。**時間上限（S6）**：C11 只看 `detected_on` ≤ min(asof, F) 的事件（錯誤事件、`error_resolved`、同鍵更正都一樣），F＝T_end 後第 `undetermined_grace_days`（20）個交易日；錯誤事件和 `error_resolved` 的 `detected_on`、`trigger_date` 缺，或格式不是 YYYY-MM-DD → 拒絕判定（M-o）；解決日早於錯誤的偵測日 → 拒絕。asof ≥ F 時，E9 以 F 那天的事件為準：那時仍未解決 → 最終 `undetermined`、建議移除、原因不是策略本身，由使用者決定；之後才解決也不會翻成 pass，要恢復得重走一個新的恢復窗。F 之後才產生的錯誤或解決事件同樣不改已定案的判定，只在報告（Verdict.notes、dropped.c11_events）列出提醒。**`confirmed_none` 證據（M-m）**：每筆查詢附 `queried_at`（帶時區，錯誤事件 `detected_on` 當天以後、解決日當天以內）、存下來的查詢回應檔 `response_file` 和 `response_sha256`；產生解決事件時和判定時都用回應檔原始 bytes 重算 sha256，對不上或沒給檔 → 拒絕；兩個來源不能附同一份回應檔。**`r_fixed` 的 `first_use_time`（M-n）**：由程式從事件檔算＝該策略（`all` → 所有策略）最早的 `e9_verdict`／`two_version_verdict` 的 `detected_on` 當天 00:00（台北），修正 commit 要早於它；呼叫端給的值只核對（日期不同、或事件檔已有判定卻給 None → 不成立）；commit 不能晚於解決日；判定時用 cutoff（min(asof, F)）當時的整份事件檔重核（L-k）。（C1 缺淨值、`r_fix_pending` 在 F 之後補齊的翻盤是既有行為，同一條上限規則 1 月一起套。） |
| `base_check` | 拿掉 `qld_replayer_commit`（改核 `r_lock.files` 的 forward_replay.py sha） |

### 4.4 seal（M-i）

> 產生 `r6_reg.sha256` 前，除了原有的基底檢查：(1) 57f7308、aa001b9 是 `r_lock.commit` 的祖先，**而且**兩個 commit
> 對 src／tests 的合併 diff 在 `r_lock.commit` 的樹上反向套得上（被 revert 或改回 → 拒絕）；(2) 三份鎖的每個檔
> sha256＝各自 commit 裡那個檔；QLD 重放器＝`r_lock.files` 的 `src/twswing/forward_replay.py`；三份鎖的 commit 都在
> r6-forward；(3) `registered_at`（含時區）、`known_market_cutoff.tw／us`、`forward_days_elapsed.tw／us`、三份鎖的
> commit 都不能是 null；(4) `dist_sha`、`oc_sha`、`ref_ledger_sha` 這時要是 null。

### 4.1 設定快照的來源（M-j）

> `config_snapshot` 的值從 T0 那個 commit（status.py 登記 T0 的 commit）的 `config/strategy.json`、`src/twswing/status.py`
> 取（`git show`；移除清單用 AST 讀，不執行），不是登記當下的檔；登記檔記那個 commit、兩個檔的 sha，以及和登記時
> 工作區比是否相同（現況：只差 `meta.backtest_at`，快照內容相同）。

### 3.3／6 `e9_verdict` 自己重算（M-h）

> `e9_verdict` 收原始資料自己算：窗（由交易日曆）、T_end 後交易日數（由日曆）、C2（由兩版 R 帳本的 `ledger_sha`
> 和登記快照 sha）、P10 與 MDD_bt（由分布結果檔，先核 `dist_sha`）、C9（自己呼叫 `e10_check`，月底只算日曆裡
> 已經結束的月份）、C10（R 每筆成交／沒成交的單在網站帳戶同日有同股同方向的單或原因碼）、C11（事件檔＋`c11.error_kinds`）。
> 呼叫端給的 `window`、`days_since_end`、`c2`、`p10`、`e10_triggers`、`c10_ok`、`c11_unresolved`、`exec` 只核對，
> 不同 → 拒絕；沒給原始資料就不收單獨的 `c10_ok`、`c11_unresolved`，C10／C11 視為沒有證據（要過的條不過）。
> 分布結果檔格式：`{"experiments": {id: {"p10": {"R": x, "excess": {b: y}}, "mdd_bt": z}}}`。
> 實際下單走完整 E9 時，E10 落後 (b) 要 T0 前 R 重放歷史（`nav_history`、`bench_history`），沒給 → 拒絕判定。
> 判定用的 `nav`、`fills`、`r_skipped` 要等於 `ledgers.locked`（就是算 `ledger_sha`、核過 C2 的那本帳；每天淨值、每筆
> 成交帳本有的欄位、沒成交的單都一樣），不同 → 拒絕；沒給就直接從那本帳取。2.3 兩版並報時，現行版那次判定綁
> `ledgers.current`，兩次要用同一對帳本（M-l，A-codereview3 加句）。

---

## 登記前更新（2026-12-25）

規則、門檻、期限都照已經簽過的，沒有改。這一段只寫：從 12/21 簽完到登記這段時間，專案變了什麼，哪些字要跟著換。

### 登記分支、commit 編號（改 4.1、4.4、A-review3 B）

- 12/23 改寫過 git 歷史，舊編號都失效。規格和審查紀錄裡的 57f7308＝`b0df7bde`、aa001b9＝`467d63fb`、1ae71d3＝`3720b257`
  （對照表 `archive/research-2026-12/commit-map.tsv`）。
- r6-forward 已經併進 main、分支刪了。登記改在 `forward-registration`（從 main 開），登記 commit 完成後合回 main，要用一般的合併（merge commit），不能 squash：壓成一個 commit，三份鎖記的 commit 就不在 main 上了。
  4.4 的「三份鎖的 commit 都在 r6-forward」跟著改成這個分支。
- 4.4 (1) 的「反向套得上」改成逐行核：兩個 commit 在 src／tests 加的每一行程式都還在、拿掉的行沒有回來。
  理由：那兩個檔 12/23 之後正常加了別的功能，前後文一變就反向套不上，修正還在也會被擋。
  逐行核擋得住 revert、刪掉、註解掉、把舊的那行加回來；擋不住「那幾行還在、但後面又被蓋掉」這種改法，那要靠
  `tests/test_r5_ledger.py`、`tests/test_paper_web.py` 的除權息測試，所以登記前那個 commit 的完整測試要是綠的。
- `scripts/r6_registration.py` 12/23 清理時拿掉，從 git 歷史還原；多一個 `finalize`：使用者說可以之後，由程式填登記時間、
  已過幾個交易日、三份鎖的 commit，規則一個字都不改。草稿不是使用者看過的那版、被手改過、有任何一題不是「同意」→ 拒絕。`known_state` 要真的行情才算得出來，finalize 不重算，
  由 GitHub 上的測試核對，所以登記前那個 commit 的測試一定要是綠的。

### D1 期限（定案）

breakout、core_satellite 的 `t_end`＝2027-12-17，分布用 12 個月窗；qld_vol 還是 2027-06-17、6 個月窗。
`distribution.window_months` 改成每個實驗各寫一個。和網站讀的 `config/forward_windows.json` 不同就不准登記。

### D8 美股 C4 的第二來源（登記前指名）

指名 StockAnalysis 網站歷史股價頁的 Open 欄（登記檔 `sources.qld_vol`）。
- 不同源的根據：那一頁寫的提供者是 S&P Global Market Intelligence，網站說明寫開盤、收盤來自 Nasdaq UTP；Yahoo Finance 的美股歷史價由
  Commodity Systems, Inc. 提供。FinMind 的美股沒寫來源、欄位和 Yahoo 一樣，證明不了不同源，不算。
- 登記前拿 T0 以前的資料比過：2026-09-04～10-20 共 32 個交易日，兩家的 QLD 開盤價每天都一樣。
- 後果：QLD 變成有可能「過」，也有可能因為開盤價對不起來「不過」。沒指名的話最多只能「無法判定」。
- 到時候拿不到就照 N2 標未驗，不准臨時換別家。

### 引擎在 T0 之後的修正（寫進 known_biases）

`r_lock` 鎖的是登記當時的版本。T0 之後改過兩批：12/20～21 的第五輪修正（成本、除權息入帳、下市出場、個股均線只算有成交的日子），
和 12/25 健檢的兩處（換檔時舊的那檔停牌或鎖跌停沒賣掉就先不買新的；分割或減資後剩不到 1 股時折成現金）。
12/25 那次改的時候前瞻已過 4 個交易日。

### ETF 換檔規則改成減碼版時（只有這一版草稿有這段）

使用者決定網站的「ETF 換檔規則」改成減碼版（加權高過 200 日線 2%：一半正二、一半 0050；低過 2%：一半 0050、一半現金）時，登記照這裡：
- 三個實驗、起點、期限、門檻、`config_snapshot` 一個字都不改。core_satellite 的七成、`comp` 的 `nav_all` 照 T0 快照的 `etf_rule`（原本的規則）。
- 登記檔的 `etf` 是原本的規則，照舊每月底算 E10 落後、只報告。減碼版不進登記，也沒有 E9 判定。
- 減碼版是 T0 之後才從 72 個設定挑的（分支 research/shallower-falls-1225），拿它從 T0 起考會用到已知的行情，所以不換進實驗。
- 網站的核心加衛星帳戶要另外存原本的 `etf_rule`，不然和 R 對不起來；網站設定和快照不同照 3.5 記 `fingerprint_change`，不影響判定；3.5 的「不得改 r6 鎖定 keys」對這一次改 `etf_rule` 例外。
- 引擎為了減碼版改檔之後，R 照 2.3 用鎖定版和現行版各跑一次；`EtfRule` 要還讀得進原本的快照。

### 即時運行的起點 L0（改 0 節 F3、2.2）

網站每日更新 12/22 就恢復了（第一次成功是台北 12/23 凌晨），修正版引擎也是那天上線，比規格寫的 1 月早。L0 1 月接線時照執行紀錄定，只影響談真錢前的條件，不影響判定。

### 使用者的答覆（改 4.1 `user_answers`）

這個 repo 是公開的，只記答案和日期，不抄對話原話。要有三項才准登記：看過整份規則說可以（`registration`）、D1 延長（`D1`）、
QLD 的第二來源（`sources_us`）。給使用者看的白話版是 `docs/r6/rules-plain.md`，登記檔記它的 sha256（`plain_page`）。

### 時間證據（改 4.4、T-decisions-v3 B2）

兩串檢查碼照原訂在對話裡給使用者。原訂「只推 tag、不推分支」是因為當時還沒合併；現在分支、main、tag 都會推，GitHub 上會有紀錄。
