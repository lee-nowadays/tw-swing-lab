# adv3 修正 1：年度轉帳執行細則 — 草稿（**待兩位簽**）

狀態：草稿，還沒 commit。分析師、交易員兩位在文末簽同意後，才在 r4-arch（接在 259c612 後）單獨一個 commit，訊息「adv3 修正 1：年度轉帳執行細則」。不和演練程式、登記檔混在同一個 commit。來源：第五輪 B 規格 v3 第 0 節、交易員 B-trader2.md 必改 3、4、6 和待確認 2、3。

## 一、為什麼要修

adv3（adv3-spec-v4.md）2.2 寫了「每年 1 月調回方案比例」和警戒、熔斷時怎麼擋，沒寫執行細則：狀態取哪一天、用什麼價算、偏離多少才動、同檔怎麼相抵、腿被擋怎麼辦、延後中狀態變了怎麼辦、轉帳日單位淨值怎麼換算。這些是真錢 1 月就會用的規則，所以補進 account_policy／policy.py，演練再引用，不在演練程式裡另寫一套。

adv3 本文不改字。

## 二、範圍（只動這些）

| 檔案 | 動的地方 |
|---|---|
| `config/account_policy.json` | `annual_transfer` 新增 7 個鍵（第三節）；`formulas.percent_basis` 一行；`budget.drift_after_review`（新增）；`spec` 欄位加註「＋adv3-amend1」 |
| `src/twswing/sim/policy.py` | `annual_transfer`；新增 `annual_transfer_recheck`；`unit_nav` 加 `flow_base_values` |
| `tests/test_policy.py` | 對應測試（第五節） |
| `review/r4/adv3-amend1.md` | 本文件 |

**不動**：S、D、警戒係數、熔斷、恢復、E10 的任何值或條文；`engine.py`、`r4_risk.py`、`portfolios.py`、`status.py`、`strategy.json`。已查：`annual_transfer`、`unit_nav` 在 src 裡只有 policy.py 自己用，改語意不影響別處。

**放寬**：除了 `budget.drift_after_review` 這個執行容忍之外，**不放寬任何門檻**。這一個放寬是：只有 1 個實際下單策略時，量化本金和「量化比例 × 帳戶」差 < 帳戶 1% 不另分閒置現金，所以 stress_total 最多超過 B 帳戶 1% × S_ref（V2 不變量 `invariant_V2` 的唯一例外）。兩位簽核。

## 三、account_policy.json 的修改內容

### `annual_transfer` 新增

| 鍵 | 內容 |
|---|---|
| `gate_state` | 警戒、熔斷狀態取前一個交易日收盤 |
| `valuation` | 金額和方向用當天開盤市值算（開盤先執行各份留著的單之後） |
| `min_drift` | 0.01，逐份定義：各份 \|開盤市值 − 帳戶總值 × 該份權重\| 的最大值 < 帳戶總值 1% → 不動（small）。兩份（量化、長期）時等於「量化偏離目標 < 1%」；半額期量化分成兩小份時照逐份算 |
| `direction` | 補錢或撥回：量化各份合計 vs 量化比例 × 帳戶總值 |
| `netting` | 量化要撥回、長期要收的同一檔（0050）按開盤價直接轉股，不收費、不算成交 |
| `blocked` | 任一腿被擋（賣：停牌、鎖跌停；買：停牌、開盤漲停），或任一份還有留著的賣單 → 整筆延後到下一個交易日重算 |
| `postponed_recheck` | 延後期間每天開盤先用前一天收盤的狀態重判：熔斷中 → 取消；當天算出的方向是補錢、且警戒中（或有未定價的實際下單策略）→ 取消；記「延後後取消」。其餘照算，延到做完為止；方向以當天算出的為準 |

原有的 `when`、`alert`、`breaker`、`unpriced_live_strategy` 不改。

### `formulas.percent_basis`（改一行）

舊：「所有跌幅都用時間加權單位淨值算（轉入轉出以當天淨值換算單位數，不算損益）」
新：「所有跌幅都用時間加權單位淨值算；轉入轉出以轉帳前那一刻（開盤成交後、轉帳前）的市值 ÷ 單位數換算單位數，不算損益（adv3-amend1）」

### `budget.drift_after_review`（新增）

「只有 1 個實際下單策略時，量化內部檢討日＝年度轉帳做完（或 small）那天，以及熔斷恢復日。allocate 的投入＝min(量化比例 × 帳戶, 量化本金)，兩者差 < 帳戶 1% 不另分閒置現金（執行容忍，adv3-amend1 唯一的放寬：stress_total 最多超過 B 帳戶 1% × S_ref）。熔斷中（年度轉帳跳過）和延後後取消的那年不做內部檢討（不 allocate、不產生閒置現金）；轉帳延後期間不做內部再平衡。」

`budget.internal_rebalance` 原文不改。

### `spec`

原字串後加「＋adv3-amend1（年度轉帳執行細則）」。

## 四、policy.py 的修改

1. `annual_transfer(quant_value, long_value, quant_ratio, *, alert, breaker_mode="normal", unpriced_live=False, sleeves=None, min_drift=0.01)`
   - **繼續回傳金額**（`{"amount", "skipped"}`，形狀不變）：真錢 1 月要算金額，不能依賴要引擎才能跑的 research 模組 r4_rebalance。
   - `sleeves`：各份開盤市值和權重的清單（量化各小份＋長期）；None＝量化、長期兩份，權重 q、1−q。權重可為 0（例如閒置現金那份：只撥出、不買進；交易員 B-trader3.md 建議，分析師接受）。
   - 判斷順序：熔斷中 → `skipped="breaker"`；逐份偏離 < min_drift × 總值 → `skipped="small"`（新值）；方向是補錢且警戒中／未定價 → `skipped="alert"`／`"unpriced"`；其餘回傳 amount＝q × 總值 − 量化合計。
   - 演練（第五輪 B）只把它當開關，金額照 r4_rebalance；演練每次呼叫都 assert 兩邊的 small 和方向一致，不一致就中止。
2. `annual_transfer_recheck(direction, *, prev_alert, prev_breaker_mode, unpriced_live=False)`：延後中每天開盤重判。熔斷中 → 取消（breaker）；direction > 0 且（prev_alert 或 unpriced_live）→ 取消（alert／unpriced）；其餘照做。
3. `unit_nav(values, flows=None, start=1.0, flow_base_values=None)`
   - `flow_base_values[t]`＝第 t 天轉帳前那一刻（開盤成交後、轉帳前）的市值，不是淨值。有值時：nav_o＝flow_base_values[t] ÷ 目前單位數，單位數 += flows[t] ÷ nav_o，當天淨值＝values[t] ÷ 新單位數。單位數為 0 時 nav_o 用前一天淨值（同現在的做法）。
   - None（預設）＝現在的收盤換算，既有行為不變。
   - 不傳淨值：避免呼叫端先算淨值再餵回來、自己驗自己。

## 五、測試（tests/test_policy.py）

- 既有 `test_unit_nav_transfers_are_not_pnl`、`test_withdrawal_day_cannot_trigger_breaker`、`test_annual_transfer_alert_and_breaker` **不動**，必須照樣過。
- 新增：
  1. 轉帳日手算：flow_base_values 開盤換算，和「(1＋轉帳前持股前收→開盤報酬) × (1＋轉帳後開盤→收盤報酬) − 1」同式；
  2. 1% 邊界：兩份剛好 1% 上下；三份時量化合計在 1% 內、但一個小份偏離超過 1% → 不是 small；加一個權重 0 那份的案例（該份 ≥ 帳戶總值 1% → 不是 small）；
  3. 延後中轉入熔斷 → 取消；
  4. 延後中轉入警戒且方向是補錢 → 取消；
  5. 延後中方向翻轉（前一天補錢、今天撥回）→ 照當天方向。

## 六、簽核（待兩位簽）

- 分析師：分析師（第五輪 B）　日期：2026-12-20　（同意；含交易員建議的「sleeves 權重可為 0」和新增測試 2 的權重 0 案例，這兩處是簽前依交易員 B-trader3.md 建議加的，交易員簽核意見見 B-trader3.md 第四節）
- 交易員：交易員（第五輪 B）　日期：2026-12-20　（同意。補一句執行上的理解、不改條文：第五輪 B 演練裡 H 觸發轉長期時，閒置現金那份若還有沒賣掉的 0050（賣單被擋），照 to_long「0050 一律直接轉」轉進長期，那張賣單同時撤掉）

兩位都簽同意才 commit；commit 後把 policy.py、account_policy.json 的 blob 記進第五輪 B 登記檔（V-a 比對）。
