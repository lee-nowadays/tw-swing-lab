# 第六輪：模擬實驗前瞻監控（E9 晉升、E10 降級）規格 v3 — 交易員

依據同 v2，另照分析師 A 第 2 次審查（A-review2.md）改：N1（程式鎖拆三份、登記 sha 另存）、N2（第二來源缺 → 未驗）、L-a～L-c；D2、D8、D10、D11 照 A 的可簽文字寫進 8.1。逐條回應見 T-response2.md。
**準據順序**：共識（r3/consensus-r3.md、analyst-discuss 第 4 節）＞ 已簽檔（wt-r4arch `config/account_policy.json`、wt-r4us `config/r4_u1_registration.json`）＞ 本規格。偏離都列在 8.1；**未簽前一律照原文**，原文不清楚取**最嚴**讀法。8.1 標「兩位已同意（待分析師最終簽核）」的項目，最終簽核前仍照「未簽時」欄。
判定**只報告**；狀態改變一律等使用者原話同意。本規格只讀檔寫成，沒跑績效、沒碰資料庫。

---

## 0. 事實

| # | 事實 | 含意 |
|---|---|---|
| F1 | 網站模擬帳戶只存整個帳戶日淨值；每份（sleeve）淨值沒存；QLD 沒有模擬帳戶 | 每份淨值、QLD 都只能重放 |
| F2 | 漏除權息修正 57f7308／aa001b9 只在 r5-engine，未合併；舊程式**每天**都漏 | 網站帳戶在修正版上線前的紀錄對不上帳 |
| F3 | Actions 1 月才恢復；`web/paper.step(engine, ctx, day, ctx_for)` 沒有開始日參數，新帳戶從當天現金開始、不往回補 | 網站帳戶最早 1 月開戶 |
| F4 | 新高突破回測每 6 個月約 15～21 筆出場；QLD 回測每年換檔約 17 次，但「一筆」＝部位 0→>0→0，遠少於此 | 照共識 30 筆，6 個月幾乎到不了（8.2 第 1 項） |
| F5 | 新高突破單獨最大跌幅約 −66%；若 ≥ 66.7%，1.5 倍線 ≤ −100% | E10 跌幅線可能數學上不會觸發（3.4） |
| G1 | account_policy：`qld_vol`、`qqq_200ma` 都是 `etf_type: false`，只有 `etf` 是 true | D8 加 `e9_type`，`etf_type` 不動 |
| G2 | 本機 prices.csv 到 2026-12-16、us_prices.csv 到 12-15 且無 QQQ／QLD | 價格檔 sha 只能 1 月下載時記 |
| G3 | U1 美股日曆：六月節 2027-06-19 週六 → 06-18 週五休市 | 美股 T_end＝**2027-06-17** |
| G4（新） | R 的實際 import 閉包（wt-r5eng）：sim/paper.py → analysis/etf.py、sim/engine.py、sim/portfolios.py；portfolios → analysis/panel.py、patterns.py、regime.py、sim/stock_strategy.py、**status.py**（`is_removed_pattern`）；patterns → status.py（`REMOVED_PATTERNS`）；QLD：web/us_daily.py → data/us.py、web/db.py（模組層 import sqlalchemy） | status.py 在 R 的閉包裡，使用者一改狀態它就變 → **C2 不能用檔案 sha 判**（N1，見 2.3） |

---

## 1. 範圍、類型、基準

錢的去處照 account_policy `etf_type`；**E9 判定類型照 `e9_type`**（D8；最終簽核前 `e9_type`＝`etf_type`）。

| id | `e9_type`（D8） | 正式前瞻淨值 | 交易（筆數、PF） | 比較基準 | 幣別 |
|---|---|---|---|---|---|
| `breakout` | 非 ETF 型 | 核心加衛星「個股」那份（30%、最多 5 檔） | 那份的個股交易 | 0050（含息） | 台幣 |
| `core_satellite` | 非 ETF 型（混合） | 整個帳戶 | 只算個股那份 | 0050 **和** `comp`＝0.7×all＋0.3×hold0050，兩個都要過（D11） | 台幣 |
| `qld_vol` | **etf**（`etf_type` 仍 false） | 重放 | 部位 0→>0→0 為一筆 | QQQ（D4）；0050 台幣、vs `qqq_200ma` 只報告 | 美元 |
| `etf`（實際下單） | etf | 「全部跟規則」帳戶重放 | 每次 00631L 進出 | 0050 | 台幣 |
| `qqq_200ma`（實際下單，待使用者確認有照做） | **etf**（`etf_type` 仍 false） | 重放 | 同 QLD | QQQ | 美元 |

- `e9_type` 只管 E9 欄位（C3 不適用、C4 要過、其餘 C5～C9 照常）。adv3 2.3 的寬鬆恢復條件（不看 PF、不比 0050）**只跟 `etf_type` 走** → 只有 `etf` 適用；`qqq_200ma`、QLD 退回後要回來，照完整 E9（`e9_type`＝etf 欄）。
- `comp`：`nav_comp(t)＝0.7·nav_all(t)/nav_all(T0)＋0.3·nav_0050(t)/nav_0050(T0)`。登記時核對 core_satellite `rebalance＝none`；不是 none → comp 改用同一再平衡規則重放。整股取整差只報告。
- **連動**：`breakout` 任一條（C1～C9）沒過 → `core_satellite` 也沒過。
- **core_satellite 報告規則（D11）**：「對 comp 過、只對 0050 不過」→ 報告和白話寫「沒過的原因是 ETF 換檔規則落後 0050，不是三成個股那份」。只影響說明，不影響判定。
- QLD 和 `qqq_200ma` 同一訊號組：E9 報告附兩者同期報酬、跌幅；晉升前置條件寫明 E8 比的是 qqq_200ma（只報告）。
- known_biases：breakout、core_satellite 共用交易，獨立實驗 2 個；QLD 和實際下單的 qqq_200ma 共用訊號。

---

## 2. 帳本

### 2.1 正式帳本＝重放 R（D10）

- R：用**登記鎖定的程式（`r_lock`）和設定快照**（4.1），從 T0 收盤現金起跑，每天 `ctx_for(d)`（資料只到 d）往前跑（`sim.paper.run_account_daily`），產出每份日淨值、成交、沒成交的單。**不讀現行 config/strategy.json。**
- 台股：本金 100 萬，照配法分份；成本 `PAPER_COSTS`（零股加收）；R5 引擎修正全開。
- QLD：us_daily `vol_target`／`band_trend`；t 收盤算、t+1 原始 open 成交；成本照 U1 base（0.25%、最低 US$15、滑價 0.05%、帳戶層級換匯 0.1%）；E4、site 只報告；股利照 U1 `dividend` 欄、預扣 30%，adj_close／close 比值只檢查；空手現金照 U1 qqq_200 慣例（DTB3 的 70%）；本金 100 萬台幣用 DEXTAUS（≤ T0 最新一筆）換美元。
- **績效判定（C1～C11）只用 R。事前寫死，不准事後換來源。**
- **帳本 sha（`ledger_sha`）**：R 輸出的正規化 CSV（UTF-8、LF、依 date／sleeve／欄位排序；金額四捨五入到 0.01、價格到 1e-4、股數整數）之 sha256。C2、月結都用它。

### 2.2 網站帳戶：作業檢查＋晉升前置條件

- **對帳（交易層級）**：對帳重放 R′＝和網站帳戶同開戶日、同本金、同 `r_lock`。網站 vs R′：交易同日、同股、同方向，股數差 ≤ 取整誤差（整股 1 張、零股 1 股）；淨值只比日報酬差 `|r_web − r_R′| ≤ 0.05%／日`，已知原因日（除權息資料晚到、資料源差異、改本金）列出後排除。網站若從 T0 補跑開戶，R′＝R。
- 對不上 → **只產生作業事件**（`reconcile_mismatch`）；只有追查出是 **R 本身**錯才影響 E9（3.3 `undetermined`）。
- `web_lock`（4.1）只用來**切對帳段**和產生 `code_change` 作業事件，不進 C2。
- **即時運行（D10，晉升前置條件，不計入 E9 過／不過）**：L0＝Actions 恢復後第一個交易日。網站模擬帳戶（QLD 為美股模擬帳戶）某交易日算「即時」＝隔天開盤前算完（`web_run_at` 早於台股 09:00 台北／美股 09:30 美東），非補跑。條件：
  1. 即時天數 ≥ 窗內 L0 之後交易日數 × 95%；
  2. L0 後有連續 ≥ 60 個即時交易日，期間 2.2 對帳沒有未解決差異。
  L0 前的補跑天數只揭露。QLD 沒有美股模擬帳戶 → E9 照判，但晉升前要先另跑滿 60 個交易日即時運行。
- 補跑開戶（8.2 第 3 項，使用者同意才做）：網站開戶 `started_on＝T0`，`web/paper.step` 加開始日參數逐日補到當天，補的天標 `backfilled`；只為顯示連續、只揭露，不算即時天數。

### 2.3 程式修正（N1：三份鎖）

| 鎖 | 內容 | 管什麼 | 改了怎麼辦 |
|---|---|---|---|
| `r_lock` | R **實際 import 閉包**（登記時跑一次 R 包裝，收 `sys.modules` 中 `twswing.*` 的檔案）＋R 包裝本身；依 G4 目前含 sim/*.py、analysis/etf.py、panel.py、patterns.py、regime.py、status.py、web/us_daily.py、data/us.py、web/db.py | **C2** | C2 判法（下） |
| `web_lock` | web/paper.py、web/daily.py（網站模擬帳戶的執行入口） | 切對帳段、`code_change` 作業事件 | 不影響判定 |
| `judge_lock` | src/twswing/forward.py | 判定程式本身 | 新舊兩版判定都跑都報；一致照報；**翻盤取較嚴**，除非兩位簽並寫 known_biases。不進 C2 |

- **C2 判法**：判定時（及每月結）用**現行程式**和**鎖定版程式**（從 `r_lock.commit` 取出）在**同一份凍結資料**上重跑 R 全窗：
  - `ledger_sha` 相同 → 視為沒變（status.py 改狀態、註解、重構都走這裡）。
  - 不同 → 新舊兩版都報；判定一致照報；**翻盤取較嚴**（不過／觸發），除非兩位簽並寫 known_biases。C2 本身不因此判不過。
  - `fingerprint_s`（設定快照）R 讀快照，正常不會變；若變了 → 程式錯，`undetermined` 直到修正。
- **登記檔 sha 另存**：`config/r6_reg.sha256`（一行：登記檔的 sha256），**不在任何鎖裡**；forward.py 執行時讀它並比對 `config/r6_forward_registration.json` 的 sha256，不符 → 拒絕執行。forward.py 不寫死任何 sha，所以改 forward.py 不會改登記 sha，反之亦然。
  - 鎖的先後：先定 forward.py 等程式 → 登記檔記三份鎖的 git commit＋檔案 sha256 → 算登記檔 sha 寫進 r6_reg.sha256 → 同一 commit。每次修訂（4.2、4.3）同 commit 更新 r6_reg.sha256，並照 4.4 給使用者新值；repo 裡的 r6_reg.sha256 和使用者手上的不同 → 判定作廢、兩位審查。
- `ledger_parts.code`（網站 config_history 用）＝`web_lock`＋網站用到的 sim 檔案 sha（自動）；只為網站分段。
- 網站帳戶：r5-engine 在 Actions 恢復前合併（8.2 第 3 項）→ 網站從 L0 就是修正版；沒合併 → 對帳會一直對不上（漏息），即時運行前置條件要等換上後才開始累計。

### 2.4 每天（每個策略 s、T0～T_end 每個交易日 t）

| 欄位 | 定義 |
|---|---|
| `date`、`data_through` | 這天；這次計算用的資料最後一天 |
| `equity`、`flow`、`unit_nav` | 那份淨值、轉入轉出（保留）、時間加權單位淨值（T0＝1.0） |
| `peak`、`dd` | 單位淨值 T0 以來最高點；`unit_nav/peak − 1`（收盤） |
| `bench_nav[b]`、`excess_cum[b]` | 每個基準 b（0050、comp、QQQ）同一修正版引擎重放、含息；`(nav_s/nav_s(T0)−1) − (nav_b/nav_b(T0)−1)` |
| `exposure`、`n_pos`、`cash` | — |
| 每筆成交 | `signal_date`、`fill_date`、`sid`、`side`、`shares`、`odd_lot`、`sim_price`、`data_open`、`official_open`、`slip_model`、`d_exec`、`gap`、`fee` |
| 沒成交的單 | 日期、股票、引擎原因碼 |
| 除權息 | 這天處理了哪些 corporate action |
| `fingerprint_s` | 設定快照 hash |
| `web_backfilled`、`web_run_at` | 網站帳戶這天是不是補跑、算完時間 |

- `d_exec`＝`(sim_price ÷ (1±slip_model)) ÷ official_open − 1`。
- `official_open` 第二來源（登記寫實際來源和備援順序）：台股整股＝上市證交所、上櫃櫃買公開行情 → FinMind；**零股**＝盤中零股日行情開盤（第一次撮合）價，拿不到標「零股未驗」，不混進 `d_exec` 平均；美股＝登記指名一家**非 yfinance 同源**來源（D8）。全部試過拿不到 → `null`，該筆記「未驗」、記資料事件。
- 模擬期能驗的執行面：開盤價對不對、單子做不做得到（漲跌停、停牌）、訊號有沒有在開盤前算出。真實成交對帳是真錢期（V5）。

### 2.5 每月（每月最後交易日收盤；美股用美股月底）

月報酬；T0 以來累計和各基準 `excess_cum`；`excess_roll6`（3.4 定義）；年化（只報告）；本月和累計已平倉筆數；T0 以來 PF；滾動 12 個月 PF（含未平倉照收盤估值）和窗內已平倉筆數；落後條件、連續幾個月；最大跌幅 vs E10 線；執行統計（含已驗／未驗筆數）；資料問題；**已結束月份 `ledger_sha`**（下月重算變了 → `data_revised` 事件，舊值保留、列前後差；翻盤取較嚴）；C2 重跑結果（同／不同）。

---

## 3. 判定

### 3.0 共同定義

| 項目 | 定義 | 來源 |
|---|---|---|
| T0 | 2026-12-18 收盤（台股、美股各自）；第一次可成交：12-21 開盤 | status.py |
| T_end（預設） | 台股 2027-06-18 收盤；美股 **2027-06-17** 收盤；T_end 收盤決定的單不算 | status.py、U1 日曆 |
| T_end（D1，只限 breakout、core_satellite） | 2027-12-17 收盤；不提早結束 | 待使用者同意 |
| 一筆交易、筆數 | 買進成交到全部賣出成交；含手續費、滑價、稅、持有期股利；只數賣出成交日在窗內的已平倉 | U1 metrics.trade |
| open_at_end／held_at_start | 照 U1；open_at_end 算 PF 不算筆數 | U1 |
| PF | 獲利總額 ÷ \|虧損總額\|；無虧損 → +∞；0 筆或全 0 → 無值；E9 遇無值不過、E10 遇無值不判 | U1 |
| 年化 | `(期末/期初)^(1/年)−1`，年＝日曆天÷365.25 | U1 |
| 百分位 | q＝10、線性 | U1 |
| 「一半」 | 未簽：`CAGR_s ≥ 0.5×CAGR_b`；D6：U1 ratio_rule（基準 ≤ 0 → `CAGR_s ≥ CAGR_b`） | 共識／U1 |
| 比較 | 未四捨五入值；「超過」「深於」嚴格；門檻一律從登記檔讀，程式無預設值 | U1 |

### 3.1 回測分布（C7、C8 用；先凍結再算前瞻）

- 和 R **同一設定**（同份額、`PAPER_COSTS`、R5 修正、QLD 用 U1 base）。現有 results 成本不同，不能直接用。
- **方法 A**：起點＝期間內每隔 21 個交易日的收盤日；窗長＝前瞻窗交易日數（6、12 個月版各一套，由 D1 決定用哪套）；起點收盤現金、隔天開盤第一次成交。**方法 B**：U1 做法（月底連續淨值切同長度窗）。D3 簽後只用 A（寫明偏離 U1）；未簽兩種取較高（較嚴）P10。
- 期間：台股 2015-01-05～2026-12-18，窗終點 ≤ T0；QLD 真 QLD 上市後（2006-07）～美股 T0。資料 1 月下載後截掉 T0 之後的列，sha256 記進登記。
- 每窗記：絕對報酬 R、R−R_b、已平倉筆數、最大跌幅、**窗末未平倉各筆的未實現報酬**（3.2 `pool_open` 用）。
- 報：P10(R)、P10(R−R_b)；有效樣本數（窗數 ÷ (窗長/21)）；P10 的塊狀拔靴 90% 區間；分年段 P10（QLD 分 2006–09、2010–21、2022–）；每窗筆數分布。
- **E10 回測最大跌幅**：同設定樣本內、兩種樣本外、全期取最深（U1 修訂 2 做法）。D9 簽後改用 3.4。

### 3.2 作業特性（檢定力）：E9 報告**必須**揭露

和 3.1 同一批算、同一批凍結，**只揭露、不改門檻、不挑參數**。

**輸入**
- `pool`：3.1 同設定全期回測（截止 T0）的已平倉交易；`r_i` 淨報酬、`w_i`＝進場金額 ÷ 那份淨值。
- `pool_open`（L-a）：3.1 方法 A 每窗窗末未平倉各筆的未實現報酬（照窗末收盤估值）和 `w`。
- `windows`：方法 A 每窗的 `n_w`、出場日距窗起點交易日數、`o_w`、單位淨值路徑。
- 優勢用整筆報酬平移：解 `c_p` 使 `PF({w_i·(r_i − c_p)})＝p`（二分法，誤差 < 1e-6）；p ∈ {1.0, 1.1, 1.3, 回測原值}。H1：c＝0；H0：p＝1.0。

**表一：交易層級抽樣（C3、C5、E10-PF）**
```
for p in targets:
    rng = numpy.random.default_rng(SEED_TRADE)          # 每個 p 重設同一種子
    for k in range(N_PATHS):                             # 20000
        w   = windows[rng.integers(len(windows))]
        ic  = rng.integers(len(pool), size=n_w)          # 已平倉從 pool 抽
        io  = rng.integers(len(pool_open), size=o_w)     # 窗末未平倉從 pool_open 抽（L-a）
        xs  = w·(r − c_p)，出場日照 w 的順序指派
        C3 = n_w ≥ 30；C5 = PF(xs) ≥ 1.1
        E10pf[m] = 每個月底：滾動 12 個月已平倉 ≥ min_trades 且 PF < 1.0
報：P(C3)、P(C5)、P(C3∧C5)、P(E10-PF 觸發)；min_trades ∈ {1,5,10,15} 全報（不拿來選，D2）
```

**表二：帳戶層級完整 E9**
```
H1：方法 A 每窗原樣套完整 E9／E10（凍結的 P10、跌幅線）
H0：同窗，每筆自出場日起那份淨值扣 c_1.0 × 進場金額（近似：不重算複利、不改持倉；報告註明）
報：通過率_H1、_H0、各條單獨通過率、E10 各條觸發率；塊狀拔靴（SEED_BOOT，B=2000）90% 區間；有效樣本數
```
- core_satellite：表一用個股那份；表二用整個帳戶、0050 和 comp。
- `etf`：只算 E10 兩種落後定義在 2015～T0 的歷史觸發率。
- C4、即時運行不能從回測模擬，表內標「不含」。C7、C8 門檻取自同批窗，H1 下各約 90% 是定義使然。

**揭露句**：「照這套規則，策略真的跟回測一樣好時，通過機會約 X%（90% 區間 a～b）；完全沒有優勢時仍有約 Y% 會通過；跟回測一樣好的策略在窗內被 E10 判退場的機會約 Z%。」

### 3.3 E9 期滿判定（T_end 後、資料齊才判；只報告）

| # | 檢查 | breakout | core_satellite | qld_vol（D8：`e9_type`＝etf） | etf 退回後恢復（adv3 2.3，只限 `etf_type`） |
|---|---|---|---|---|---|
| C1 | T0～T_end 每個交易日都有 R 淨值 | ✓ | ✓ | ✓ | ✓ |
| C2 | R 用鎖定程式和快照，或重跑 `ledger_sha` 相同（2.3） | ✓ | ✓ | ✓ | ✓ |
| C3 | 已平倉 ≥ 30 筆 | ✓ | 個股那份 | 不適用 | 不適用 |
| C4 | 執行無系統差異（下） | 只報告 | 只報告 | **要過** | **要過** |
| C5 | PF ≥ 1.1（含 open_at_end；全窗 0 曝險 → 無值 → 不過，D7） | ✓ | 個股那份 | ✓ | 不看 |
| C6 | 年化 ≥ 一半基準 | vs 0050 | vs 0050 **且** vs comp（D11） | vs QQQ（D4） | 不看 |
| C7 | 前瞻 R ≥ 回測 P10(R) | ✓ | 整個帳戶 | ✓ | 不看 |
| C8 | 前瞻 R−R_b ≥ 回測 P10(R−R_b)，每個要比的基準都要過 | ✓ | 同 C6 | 同 C6 | 不看 |
| C9 | 窗內沒觸發 E10 | ✓ | ✓ | ✓ | — |
| C10 | 訊號都照規則下單（R 的每個訊號在網站帳戶隔天有對應單或引擎原因碼） | 只報告 | 只報告 | 只報告 | **要過** |
| C11 | 窗內沒有未解決的程式或資料錯誤事件 | 只報告 | 只報告 | 只報告 | **要過** |

- D8 最終簽核前，qld_vol 照未簽欄：`e9_type` 缺 → 非 ETF 型（C3 適用、C4 只報告）。
- core_satellite 另加：breakout 任一條沒過 → 不過。
- **C4 定義（D12＋N2）**：令 n＝窗內整股成交筆數，n_v＝其中有 `official_open`（已驗）的筆數。
  1. n＝0（沒有成交）→ 新進策略（`e9_type`＝etf）**不過**（D7：沒有證據不算過）；etf 退回後 **過**（adv3 2.3：沒換檔就沒有可錯的成交）。
  2. n > 0 且 n_v < n／2 → C4＝**「未驗」** → E9 **`undetermined`**，原因寫「資料供應（第二來源開盤價缺），不是策略」。
  3. n_v ≥ n／2 → 用已驗筆：`mean|d_exec| ≤ 0.10%` **或** `d_exec` 平均 90% t 區間整段在 ±0.10% 內 → 過；否則不過。
  - QLD：登記時指不出非 yfinance 同源的美股開盤價來源 → QLD C4 預先標「無法驗證」，E9 最多 `undetermined`，不會 `pass`（D8）。
  - 另報 n、n_v、區間寬度、零股未驗筆數。未簽 D12 → 第 3 步照 U1 原文（區間含 0 或平均絕對差 ≤ 0.10%）；第 1、2 步照上。
- 結果：`pass`／`fail`／`undetermined`。
  - `undetermined` 只來自：R 本身（資料缺補不齊、R 程式錯待修）或 C4 第 2 步（第二來源供應不足）。網站差異不算。
  - 不延長交易窗，只延後判定；T_end 後 20 個交易日仍無法判 → 報告「無法判定；照共識不延期，建議移除；原因不是策略本身（寫明哪一項）」，由使用者決定。
- `pass` ≠ 晉升。**晉升前置條件**（adv3 2.4、第 3 節）：**2.2 即時運行（D10）**、使用者選好比例、放得進 B_i、量化不在警戒或熔斷、使用者個別同意、qqq_200ma 的 S／D 已算出、美股下限已算出、E8 增量（QLD 比 qqq_200ma）。附「同期在跑幾個模擬實驗」。
- `fail` → 建議「移除」；重測照 E11。
- etf 退回後那欄過 → 建議「半額恢復」（adv3 2.3）；恢復前同樣要滿足 2.2 即時運行條件。

### 3.4 E10 判定（期中；只報告）

**模擬實驗（觸發 → 建議移除）**

| 條件 | 何時查 | 算法 |
|---|---|---|
| 跌幅 | 每交易日收盤 | `dd_t < −1.5 × |MDD_bt|`（breakout 那份、core_satellite 整個帳戶、QLD 美元）。**線 ≤ −100% → 標「不可能觸發」**，網站、報告、白話照寫。D9 簽後：MDD_bt 改用 3.1 方法 A 同長度窗中最深一窗 |
| 滾動 PF | 每月最後交易日 | 窗＝(max(T0, m−12 個月), m]；含未平倉照 m 收盤估值；已平倉 < `min_trades` → 不判；否則 PF < 1.0 → 觸發。`min_trades`＝5（D2；最終簽核前＝1） |
| 落後 | 每月最後交易日 | 任一成立即觸發：(a) `excess_cum(m) < −0.15` 連續 6 個月底（U1 lag_rule）；(b) `excess_roll6(m) < −0.15` |

- **`excess_roll6(m)` 定義（L-b）**：`(nav_s(m)/nav_s(m₆) − 1) − (nav_b(m)/nav_b(m₆) − 1)`，m₆＝m 往前第 6 個月的月底收盤（例：m＝2027-06-30 → m₆＝2026-12-31）。不用月報酬相加。模擬實驗要求 m₆ ≥ T0，否則不判。
- core_satellite：對 0050、comp 各算，**任一**觸發即觸發（D11）。
- 揭露：6 個月窗月底是 12/31、1/29、2/26、3/31、4/30、5/31；(a) 只有 5/31 一次可能；(b) 6 個月窗內不會成立。breakout 在 6 個月版若跌幅線也不可能，E10 實質只剩 PF 一條（known_biases）。

**實際下單（etf；qqq_200ma 在使用者確認有照做後）（觸發 → 建議退回模擬實驗，重新計 6 個月）**
- 落後：(a) 從 A＝2026-12-18 累計，連續 6 個月底；(b) `excess_roll6`（用 T0 前歷史，R 重放「全部跟規則」帳戶和 hold0050）。**任一**觸發即觸發。第一次檢查 2026-12-31。登記檔 `known_state` 寫 (b) 在 2026-11-30 和登記時最後已收盤月的值。
- 滾動 PF：`min_trades`＝5（D2）。ETF 規則每年約 1 筆 → 對 etf **實質不判**（與 adv3 2.3「ETF 型不看 PF」一致，known_biases）。最終簽核前＝1：「12 個月內唯一一筆虧損」就會觸發，照實報告。
- 跌幅：只有 1 個實際下單策略時不設單策略跌幅線（account_policy `demotion.single_live_strategy`）；2 個以上用 D_i。熔斷由 `policy.breaker_step()` 判；同日熔斷＋降級 → 只熔斷、降級次數照記；24 個月內第二次降級 → 建議移除。

**觸發後**：記事件、網站顯示「碰到退場條件（等你決定）」，狀態不動。補跑期才發現的觸發 → 記 `trigger_date`、`detected_on`，標「事後標記，當時不可能隔天執行」。E10-PF 觸發的白話說明附 3.2 的誤殺率（D2）。

### 3.5 邊界

| 情況 | 處理 |
|---|---|
| 0 筆 | PF 無值：C5 不過；E10-PF 不判；C3 照數 |
| 只有未平倉 | 算 PF（open_at_end），筆數 0 |
| 整天沒價格 | R 等資料補齊才往前；T_end 後 20 交易日仍缺 → `undetermined`。停牌照引擎原因碼，不算缺資料 |
| 補跑（12/18～1 月、之後任何中斷） | R 照算；網站那幾天標 `backfilled`、不算即時天數；白話說明「事後補算」 |
| 12/18 前／修正前漏除權息 | R 從 T0 現金起跑、用修正版，不受影響；網站修正前段只做「去掉除權息影響」的報酬比對，不進對帳 |
| 除權息資料晚到 | 網站漏、R 不漏 → 作業事件；持有 ETF 隔夜跳空 < −2% 且無對應 action → `missing_action_suspect` |
| 改本金、換輪 | R 不受影響；網站對帳改只比報酬，記事件 |
| 設定改了 | R 讀快照，不受影響；網站設定和快照不同 → `fingerprint_change`（作業）；1 月研究流程檢查：不得改 r6 鎖定 keys |
| status.py 或其他 `r_lock` 檔改了 | 不直接判 C2；照 2.3 重跑比 `ledger_sha` |
| forward.py 改了（1 月接線、修 bug） | 照 2.3 `judge_lock`：新舊兩版判定都報，翻盤取較嚴 |
| web/paper.py 改了（加開始日參數等） | 只切對帳段、記 `code_change`；不影響判定 |
| 第二來源缺 | 照備援順序全試過才標「未驗」；有成交但已驗 < 一半 → C4 未驗 → `undetermined`（N2）；沒有成交才照 D7 |
| 到期日休市 | 取之前最後交易日 |

---

## 4. 登記和防偷看

### 4.1 登記檔 `config/r6_forward_registration.json`＋`config/r6_reg.sha256`（同一單獨 commit）

| 欄位 | 內容 |
|---|---|
| `registered_at` | commit 時台北時間（ISO，含時區） |
| `spec_sha256` | 簽核版規格 sha256 |
| `known_market_cutoff` | 登記 commit 當下最後已收盤交易日：`tw`、`us`；`forward_days_elapsed`（台股、美股各一）；寫明「這段行情登記時已公開」 |
| `local_data_through` | 本機 prices.csv、us_prices.csv 截止日 |
| `known_state` | etf 規則 `excess_roll6` 在 2026-11-30 和 cutoff 月的值、規則和 0050 從高點跌幅；能用 R 算就用 R，不能就寫「粗估、來源、方法」 |
| `experiments[id]` | `etf_type`、`e9_type`、基準、本金、份額、幣別、T0、T_end（依 D1）、成本、交易定義 |
| `config_snapshot[id]` | 鎖定 keys 完整值（breakout：patterns.breakout、kept、max_positions、universe_top_n、stop_mode、skip_if_stop_capped；core_satellite 另加 etf_rule、core_weight、rebalance；QLD：TARGET_VOL、BAND、檔位）和 sha256（＝T0 `fingerprint_s`） |
| `r_lock` | git commit＋R import 閉包每個檔案 sha256（自動收集，2.3）＋鎖定版在凍結 T0 前資料上的參考 `ledger_sha`（1 月資料到位後由 4.3 修訂填一次） |
| `web_lock`、`judge_lock` | git commit＋檔案 sha256 |
| `thresholds` | E9 C3=30、C5=1.1、C6 0.5、C4 0.001；E10 dd_mult 1.5、pf_min 1.0、min_trades、lag_pp 0.15、lag_months 6；ratio 規則；即時運行 0.95、60 |
| `distribution`、`oc` | 方法、期間、步長、窗長、`SEED_TRADE＝20261218`、`SEED_BOOT＝20261219`、N_PATHS、B；`dist_sha`、`oc_sha` 先為 null |
| `sources` | 主要和第二來源、備援順序、是否同源；QLD 美股開盤價指名來源，或 `"unverifiable"` |
| `decisions` | D1～D13：簽核狀態（兩位署名、日期）、採用值、未簽時預設 |
| `user_answers` | 使用者原話、日期 |
| `deviations`、`known_biases`、`amendments` | 偏離和簽核；第 9 節；空陣列 |

`config/r6_reg.sha256`＝上檔 sha256，不在任何鎖裡；forward.py 讀它比對，不符 → 拒絕執行。

### 4.2 只准改嚴

- 登記後只准**改嚴**；每次修訂單獨 commit（同時更新 r6_reg.sha256），`amendments[]` 加一筆：改了什麼、舊值、新值、理由、修訂當下 `known_market_cutoff`。
- 方向表（程式表＋測試）：C3 ↑、C5 ↑、C6 倍數 ↑、C4 容忍度 ↓、dd_mult ↓、pf_min ↑、min_trades ↓、lag_pp ↓、lag_months ↓、即時運行比例 ↑、天數 ↑、加基準（只加不減）。
- **不准改**：T0、T_end、`etf_type`／`e9_type`、基準替換、分布方法、成本、種子、快照、三份鎖的登記值（程式改了走 2.3，不改登記）。
- 唯一例外：`dist_sha`、`oc_sha`、`r_lock` 參考 `ledger_sha` 從 null 填一次（4.3）。
- D1 使用者答覆只在登記 commit 前有效；登記時沒答 → 6 個月，之後不得延長。
- 登記目標：兩位簽完立即 commit，最晚 2026-12-31 收盤前。

### 4.3 凍結順序（用 git）

1. 登記 commit（`dist_sha`、`oc_sha`、參考 `ledger_sha`＝null）。
2. 1 月下載資料 → 算 3.1、3.2 → `results/r6_forward_dist.json`、`results/r6_forward_oc.json` → 修訂 commit 填 sha。
3. 之後才准第一次算前瞻。程式檢查：任一 sha 為 null → 拒絕；`results/forward_status.json` 或 `forward_events.jsonl` 出現在步驟 2 commit 或其任何祖先的樹裡 → 拒絕。

### 4.4 時間證據：sha 交給使用者留存

1. 登記 commit 後，協調者算 `config/r6_reg.sha256` 內容和 `git rev-parse HEAD`。
2. 在對話裡把兩串值和 `known_market_cutoff` 給使用者請他留著。不要求使用者做別的事。
3. 每次修訂照樣給新值。
4. 日後驗證：重算登記檔 sha256，和 r6_reg.sha256、使用者手上的值三方比；不同 → 判定作廢、兩位審查。
5. 推 GitHub 研究分支當第二證據：使用者同意才做（8.2 第 2 項）。

---

## 5. 輸出

### 5.1 網站 `results/forward_status.json`（每策略一筆；網站只讀）

```json
{"id":"breakout","status":"paper","proposed_status":null,
 "window":{"start":"2026-12-18","end":"2027-06-18","trading_days_done":0,"trading_days_left":0},
 "data_through":"","ledger":"replay",
 "live_run":{"L0":null,"live_days":0,"backfilled_days":0,"ratio":null,"streak":0,"met":false},
 "e9":{"state":"pending|pass|fail|undetermined","reason":"","progress":[{"id":"C3","value":0,"limit":30}]},
 "e10":{"state":"ok|triggered","checks":[{"id":"dd","value":0.0,"limit":null,"impossible":true},
   {"id":"pf12","value":null,"n":0,"min_trades":5},{"id":"lag_a","value":0.0,"streak":0},{"id":"lag_b","value":null}],
   "first_trigger":null},
 "c2":{"same_ledger":true,"two_versions":false},
 "oc":{"pass_if_edge":null,"pass_if_no_edge":null,"e10_false_kill":null},
 "execution":{"fills":0,"verified":0,"mean_d":null,"mean_abs_d":null,"odd_lot_unverified":0,"skipped":{}},
 "issues":[],"plain":"","needs_user":false,"registration_sha":""}
```
`status` 只來自 status.py；`proposed_status` 只在 E9 期滿或 E10 觸發時有值。期中只顯示 C1、C3 進度和 E10 各條距離（外觀；防線是 4.2～4.4）。

### 5.2 白話說明（範本）

- 期中：「新高突破（模擬，不是真錢）：12/18 起跑，跑了 X 個交易日，還有 Y 天到 6/18。出場 N 筆（期滿要 30 筆，照過去速度 6 個月約 15～21 筆）。退場條件：跌幅那條因為回測本來就跌很深，實際上不會碰到；另外兩條目前沒碰到。期滿才判定。」
- **期初揭露（L-c，依 D1、D8 結果選句）**：
  - 新高突破、核心加衛星，D1 不延長：「照現行規則，這兩個 6/18 幾乎一定以『出場不到 30 次』被建議移除。」延長：「延長到 2027/12/17，粗估約五成到九成多的機會湊滿 30 次。」
  - QLD（D8 簽後）：「QLD 版不看交易次數；能不能過，取決於報酬檢查和『模擬成交價對不對』，後者要有第二家美股開盤價資料，找不到的話最多只能『無法判定』。」
  - 共通：「就算策略真的跟回測一樣好，通過機會約 X%；完全沒優勢也有約 Y% 會過——這套檢查分不太出好壞。」（X、Y 來自 3.2，1 月算出前寫「1 月算出」）
- 補跑：「這幾天是事後補算的。規則沒改所以照樣算數，但那幾天如果真要照做，當時其實沒有訊號可看。」
- E10-PF 觸發：「核心加衛星在 3/31 碰到『最近 12 個月賺的不夠賠的』條件。參考：跟回測一樣好的策略，在這條也有約 Z% 會碰到。照事先定的規則建議移除這個模擬實驗；不影響真錢。你同意前網站照舊。」
- core_satellite 只輸 0050：「沒過的原因是 ETF 換檔規則落後 0050，不是三成個股那份。」
- 實際下單 E10：「ETF 換檔規則（你真的在照做的）在 12/31 碰到『落後 0050』條件：……。照規則建議退回模擬 6 個月，那份錢照規則出場狀態放 0050（不賣成現金）。你同意前什麼都不動。」
- E9 過：「QLD 版全部檢查都過。這只代表可以開始談要不要用真錢，不是建議投入。還要先：網站模擬帳戶即時跑滿 60 個交易日……。同時有 3 個模擬實驗在跑，挑表現好的有運氣成分；這套檢查沒優勢時也有約 Y% 會過。」
- E9 沒過：「新高突破期滿沒過：……（列沒過的那幾條）。照規則不延期，建議移除；要再試要等新的 6 個月資料。」
- E9 無法判定（N2）：「QLD 版期滿無法判定：有 N 筆成交，但只有 M 筆找得到第二家開盤價可核對。原因是資料供應，不是策略。照規則不延期，要不要移除由你決定。」

### 5.3 事件 `results/forward_events.jsonl`（只能新增）

每筆：`event_id`（內容 hash）、`dedup_key`＝(strategy, kind, trigger_date)、`supersedes`、`strategy`、`kind`（`e10_trigger`、`e9_verdict`、`data_gap`、`backfill`、`fingerprint_change`、`code_change`（附哪份鎖）、`two_version_verdict`、`reconcile_mismatch`、`data_revised`、`missing_action_suspect`、`exec_unverified`、`user_decision`）、`trigger_date`、`detected_on`、`values`、`thresholds`、`registration_sha`、`ledger_sha`。更正＝新增一筆引用舊 `event_id`。

**改狀態**：只在使用者原話同意後，由協調者把原話、日期、對應 `event_id` 記進 `config/status_decisions.json`，再單獨 commit 改 status.py；測試檢查 status.py 每個和 T0 不同的狀態都有同意紀錄。（status.py 改了 → 照 2.3 重跑比 `ledger_sha`，不影響 C2。）

---

## 6. 程式介面

純函式 `src/twswing/forward.py`（不碰資料庫、不 import sqlalchemy、不 import web.*；門檻全部從 `reg` 讀，**無預設值**）；R 包裝 `src/twswing/forward_replay.py`（在 `r_lock` 裡）；讀資料庫、git、網站接線 `web/forward_io.py`（1 月）。

```python
window(exp_id, reg, calendar) -> Window
unit_nav(equity: Series, flow: Series) -> Series
drawdown(nav: Series) -> tuple[Series, float]
dd_line(mdd_bt, mult) -> DdLine                                     # impossible 旗標
round_trips(fills, divs, marks, start, end) -> list[RoundTrip]
profit_factor(rts) -> float | None
cagr(nav, start, end) -> float
half_rule(cagr_s, cagr_b, rule: str) -> bool                       # "literal" | "u1_ratio"
rolling_pf(rts, asof, t0, months, min_trades, marks) -> PfCheck
excess_roll6(nav_s, nav_b, m, month_ends) -> float | None          # L-b
lag_checks(nav_s, nav_b, month_ends, t0, pp, months) -> LagCheck  # (a)、(b)
exec_check(fills, official_open, tol, rule, is_new: bool) -> ExecCheck  # pass|fail|unverified（N2）
percentile(xs, q) -> float
fresh_start_windows(run_fn, starts, n_days, cutoff) -> DataFrame   # 拒收 cutoff 後資料
u1_style_windows(nav, month_ends, n_months, cutoff) -> DataFrame
shift_for_pf(r, w, target) -> float
oc_trade_level(pool, pool_open, windows, reg, seed, n_paths) -> DataFrame
oc_window_level(windows, reg, c0, seed, b) -> DataFrame
composite_nav(nav_all, nav_0050, w_core) -> Series
fingerprint(cfg_snapshot, keys) -> str
file_shas(paths) -> dict
ledger_sha(ledger_rows, fills) -> str                               # 2.1 正規化
c2_check(ledger_sha_locked, ledger_sha_current, fp_t0, fp_now) -> C2Result   # same | two_versions | broken
stricter(verdict_a, verdict_b) -> Verdict                           # 翻盤取較嚴（2.3 共用）
live_run_check(run_log, l0, window_end, ratio, streak, recon) -> LiveRun   # D10
reconcile(web_fills, web_nav, rprime_fills, rprime_nav, tol_daily) -> ReconCheck
e9_verdict(inputs, reg) -> Verdict
e10_check(inputs, reg, asof) -> list[Trigger]
amendment_ok(old_reg, new_reg, direction_table) -> bool
reg_sha_ok(reg_bytes, sha_file_text) -> bool
freeze_order_ok(dist_commit_tree_paths) -> bool                     # 4.3；git 讀取在 forward_io
status_row(verdicts, triggers, meta) -> dict
plain_text(row) -> str
new_events(prev, row, asof) -> list[dict]
```

`forward_replay.py`：`run_replay(reg, ctx_for, days) -> Ledger`、`import_closure(run_fn) -> list[path]`（跑一次收 `sys.modules` 中 `twswing.*` 的檔案）。

### 6.1 測試（合成資料）

v2 全部保留（刪「`REG_SHA256` 不符 → 拒絕」），另加或改：
- N1：`r6_reg.sha256` 不符 → 拒絕；改 forward.py 內容不改變登記 sha、`reg_sha_ok` 仍過；`r_lock` 不含 web/paper.py、forward.py；`import_closure` 含 status.py；`c2_check`：帳本相同 → same、不同 → two_versions（C2 不因此不過）、快照變 → broken；`stricter`：一過一不過 → 不過、一未觸發一觸發 → 觸發；`ledger_sha` 欄位順序、浮點雜訊（< 四捨五入位數）不影響。
- N2：`exec_check` n＝0 新進 → fail、退回 → pass；n＝10、n_v＝4 → unverified → `e9_verdict`＝undetermined、原因「資料供應」；n_v＝5 → 進等價檢定；QLD 來源 `"unverifiable"` → 最多 undetermined。
- D10：`live_run_check` 94% → 未滿；95% 且連續 60 → 滿；連續 60 中有未解決對帳差異 → 未滿；補跑天不算；E9 結果不受 live_run 影響。
- D2：min_trades 5：4 筆全虧不判、5 筆 PF<1 觸發；etf 一年 1 筆 → 不判。
- D8：`e9_type`＝etf 時 C3 不適用、C4 要過；`etf_type` false 的 qqq_200ma 退回後不得走 adv3 2.3 恢復欄。
- D11：core_satellite 對 comp 過、對 0050 不過 → 不過，且 `plain_text` 含「ETF 換檔規則」原因句；E10 落後任一基準觸發即觸發。
- L-a：`oc_trade_level` 未平倉從 `pool_open` 抽；L-b：`excess_roll6` 用淨值比不用月報酬相加（給一組兩者不同的資料）。
- `amendment_ok`：改三份鎖登記值 → 失敗；`dist_sha`／`oc_sha`／參考 `ledger_sha` 各填一次過、兩次失敗。
- forward.py 不 import sqlalchemy、web.*（靜態檢查）。

### 6.2 1 月前現在就能做（每項一行；只寫程式和測試，不碰資料庫、不連網、不改網站）

1. `forward.py` 骨架與資料型別（Window、RoundTrip、PfCheck、LagCheck、ExecCheck、C2Result、LiveRun、Verdict、Trigger）＋「不 import sqlalchemy／web.*」測試。
2. `window()`＋日曆：美股 2027-06-17、台股休市前移、12 個月版 2027-12-17。
3. `unit_nav`、`drawdown`、`dd_line`（≤ −100% → impossible）、`cagr`、`percentile`。
4. `round_trips`、`profit_factor`（open_at_end、held_at_start、QLD 0→>0→0 一筆）。
5. `half_rule` 兩版（基準負時結果不同的測試）。
6. `rolling_pf`（min_trades 從 reg 讀，5 與 1 的測試）。
7. `excess_roll6`、`lag_checks` (a)(b)（任一觸發、窗未滿不判）。
8. `exec_check` 三段（0 筆／未驗／等價檢定）＋零股不混入。
9. `composite_nav`（rebalance＝none 時等於重放）。
10. `shift_for_pf`、`oc_trade_level`（含 `pool_open`、同種子同結果、各 p 共用隨機數）、`oc_window_level`。
11. `fresh_start_windows`、`u1_style_windows`（拒收 cutoff 後資料）。
12. `fingerprint`、`file_shas`、`ledger_sha`（正規化）、`c2_check`、`stricter`。
13. `live_run_check`（95%、連續 60、對帳差異、補跑不算）。
14. `reconcile`（只產生作業事件）。
15. `e9_verdict`（各欄、C4 未驗 → undetermined、core_satellite 連動與原因句）、`e10_check`。
16. `amendment_ok`＋方向表、`reg_sha_ok`、`freeze_order_ok`（輸入是路徑清單，git 讀取留給 1 月）。
17. `status_row`、`plain_text`（5.2 全部範本）、`new_events`（dedup／supersedes）。
18. `forward_replay.py`：`run_replay` 包裝＋`import_closure`，用本機 prices.csv（到 12-16）做 ETF 部分整合測試（碰不到前瞻日）。
19. 登記檔草稿 `config/r6_forward_registration.json`＋產生 `r6_reg.sha256` 的小腳本（草稿不 commit，等兩位簽）。
20. account_policy 加 `e9_type` 的草稿＋測試（D8 最終簽核後單獨 commit）。
21. `known_state` 用本機資料先算 etf 規則 `excess_roll6` 在 11/30 的值（標「粗估、資料到 12-16」）。

### 6.3 等 1 月

下載資料（要同意）→ 3.1、3.2 → 凍結 → 修訂填 sha → 才算前瞻；個股、美股、DTB3、第二來源開盤價、盤中零股行情；r5-engine 合併、網站補跑開戶（要同意）；讀正式資料庫對帳（要同意）；`web/forward_io.py` 接線、git 祖先檢查；美股模擬帳戶（QLD 即時運行）。

---

## 7. 事後挑選和偷看未來

| 風險 | 防法 |
|---|---|
| 12/18 後行情已公開，看方向選定義 | 盡快一次登記；`known_market_cutoff`、`forward_days_elapsed`、`known_state`；只准改嚴；有爭議取較嚴 |
| 登記時間造假 | sha 交使用者留存；r6_reg.sha256 三方比；可選 push 遠端 |
| 分布、OC 看到前瞻後才算 | git 順序檢查（4.3） |
| 網站和重放挑好看的 | 只有 R 算數；網站只產生作業事件和晉升前置條件 |
| 窗內改程式重寫前瞻 | `r_lock`＋重跑比 `ledger_sha`；`judge_lock` 兩版都報；翻盤取較嚴 |
| 1 月研究改到 strategy.json | R 讀快照 |
| 選基準讓混合型好看 | 0050 保留，comp 只能加（D11） |
| 延長期限救筆數 | 只能登記前由使用者同意，固定長度（D1） |
| 選對自己有利的分類 | `e9_type` 只管 E9、`etf_type` 不動；兩位簽、單獨 commit（D8）；寫明對 QLD 有利 |
| 用回測挑門檻 | min_trades 固定 5，不用回測挑（D2） |
| 回測最大跌幅挑段 | 一律最深；D9 只能更嚴 |
| 資料修正後重判 | 月結 `ledger_sha`、`data_revised`；翻盤取較嚴 |
| 第二來源缺被當成「通過」或「策略差」 | 已驗 < 一半 → 未驗 → undetermined（N2） |
| 同時 3 個挑贏家 | 晉升報告寫同期幾個、哪些共用 |
| T0 台股收盤訊號在登記時已知 | 不影響報酬；known_biases |

---

## 8. 待決事項

### 8.1 D 表（未簽＝原文；原文不清楚＝最嚴讀法）

| # | 問題 | 採用文字 | 狀態 | 未簽時 |
|---|---|---|---|---|
| D1 | 6 個月到不了 30 筆 | breakout、core_satellite 改**固定 12 個月**到 2027-12-17，不提早結束；C3 仍 30；分布用 12 個月窗 | 兩位同意做法；**要使用者**在登記前答 | 照共識 6 個月 |
| D2 | E10-PF 最少幾筆才判 | min_trades＝5，適用所有模擬實驗和實際下單策略；{1,5,10,15} 的觸發率只在 3.2 揭露，不用來選。etf 每年約 1 筆 → E10-PF 對 etf 實質不判（與 adv3 2.3 一致），寫進 known_biases。E10-PF 觸發的白話說明附 3.2 的誤殺率。 | **兩位已同意（待分析師最終簽核）** | 1（原文無下限） |
| D3 | 回測分布做法 | 方法 A（從現金起跑、全期、21 日步長） | 兩位同意 | A、B 取較嚴 |
| D4 | 美股基準 | QQQ；0050 台幣只報告 | 兩位同意 | 0050（台幣） |
| D5 | 實際下單落後定義 | (a)(b) 任一觸發 | 兩位同意 | 同提案 |
| D6 | 基準負時「一半」 | U1 ratio_rule | 兩位同意 | 照字面 |
| D7 | ETF 型全窗 0 曝險 | 不過；E11 後重測 | 兩位同意 | 同提案 |
| D8 | QLD 分類 | account_policy 加 `e9_type`（只管 E9：C3 不適用、C4 要過，其餘 C5～C9 照常）：`qld_vol`、`qqq_200ma` 為 `etf`，其餘同 `etf_type`。`etf_type` 不變，adv3 2.3 的寬鬆恢復條件（不看 PF、不比 0050）只跟 `etf_type` 走，qqq_200ma、QLD 不適用。單獨 commit、兩位簽，登記前完成。QLD 的 C4 第二來源在登記檔指名一家非 yfinance 同源的美股開盤價；登記時指不出 → QLD C4 預先標「無法驗證」，E9 最多 `undetermined`，不會 `pass`。 | **兩位已同意（待分析師最終簽核）**；寫明對 QLD 有利 | account_policy：非 ETF 型、C3 適用 |
| D9 | breakout 跌幅線形同虛設 | MDD_bt 改用同長度窗最深一窗 | 兩位同意 | 原文＋「不可能觸發」 |
| D10 | 網站帳戶在 E9 的角色 | 績效判定（C1～C11）只用重放 R。C0 不計入 E9 的過／不過，改列晉升前置條件：從 Actions 恢復後第一個交易日 L0 起，網站模擬帳戶（QLD 為美股模擬帳戶）即時運行（隔天開盤前算完，非補跑）的天數 ≥ 窗內 L0 後交易日的 95%，且 L0 後連續 ≥ 60 個交易日、交易層級對帳（2.2）沒有未解決差異。L0 前的補跑天數只揭露。QLD 沒有美股模擬帳戶 → E9 照判，但晉升前要先另跑滿 60 個交易日即時運行。（交易員補一句：etf 退回後半額恢復前同樣適用。） | **兩位已同意（待分析師最終簽核）** | v2：C0 是 E9 必要（QLD 無帳戶 → 不過） |
| D11 | core_satellite 基準 | core_satellite 的 C6～C8 對 0050 和 comp 都要過；E10 落後對兩者各算、任一觸發即觸發。只對 0050 不過時，報告寫明原因是 ETF 換檔規則。 | **兩位已同意（待分析師最終簽核）** | 只比 0050（comp 只報告） |
| D12 | C4 定義 | 等價檢定版；加 N2 三段（0 筆／未驗／檢定） | 兩位同意（N2 段待分析師核對） | U1 原文＋N2 三段 |
| D13 | QLD 成本 | U1 base 判定，E4／site 只報告 | 兩位同意 | E4 每邊 0.2% |

### 8.2 要使用者決定（依回答期限排）

1. （請在 12/31 前回答）新高突破、核心加衛星這兩個模擬實驗，要不要從 6 個月延長成 12 個月（到 2027-12-17，中途不提早結束）？不延長的話，6/18 它們幾乎一定因為「交易次數不夠 30 次」被建議移除；延長後大約有五成到九成多的機會湊滿。不影響真錢。
2. 規則定好後，要不要讓我們把規則檔上傳到 GitHub（不影響網站）？GitHub 會記下時間，證明我們之後沒偷改。不要的話，我們只把兩串檢查碼傳給你，請你留著。
3. 網站上的模擬帳戶有個「漏算股息」的錯，修好的版本還沒放上網站。要不要在 1 月前換上，並讓網站模擬帳戶從 12/18 開始補算？不換的話，判定照樣能做，但要談真錢前得等換上之後，網站帳戶再自己跑滿約 3 個月。
4. 1 月要不要下載過去的股價和開盤價資料來算比較基準（會用掉 FinMind 的免費額度，不動網站資料）？不下載的話，6/18 會「無法判定」。
5. 1 月要不要讓我們讀網站的資料庫（只讀），核對網站模擬帳戶算得對不對？不要的話，報告標「網站未核對」，判定不受影響。
6. 美股 QQQ 200 日線那套，你實際有照著做嗎？

**告知（不用回答）**
- 以後碰到期滿判定或退場條件，網站只會標「碰到條件，等你決定」，你說好之前什麼都不改。
- 你真錢在用的 ETF 換檔規則，最近半年落後 0050 約 20 個百分點（**粗估**：用 11/30 前資料、還沒用正式重放算），12/31 第一次檢查可能就碰到退場條件；碰到也只報告、建議，不會自動改，你同意前什麼都不動。

---

## 9. known_biases（登記時寫入）

- 登記時前瞻已過 N 個交易日（`forward_days_elapsed`），行情已公開。
- T0 台股：status.py 登記 12-19 00:44（台北）晚於 12/18 收盤；收盤訊號登記時已知（不影響報酬）。
- breakout、core_satellite 共用交易；QLD 和實際下單的 qqq_200ma 共用訊號；同期 3 個實驗。
- breakout E10 跌幅線可能不會觸發（D9 未簽時）；6 個月版落後條件只有 5/31 一次機會。
- E10-PF 在 min_trades＝5 時對 etf 實質不判（D2）。
- QLD `e9_type`＝etf：免 30 筆，對 QLD 有利（D8）；美股第二來源找不到 → 最多 undetermined。
- 3.2 H0 帳戶層級是近似（不重算複利、不改持倉）。
- 網站帳戶 1 月才開；12/18～L0 全為補跑、不算即時；修正前網站紀錄漏除權息。
- QLD 分布含 2008（P10 較鬆，分年段已揭露）。
- status.py 在 R 的 import 閉包內；改狀態不影響 R 的結果由 `ledger_sha` 重跑驗證，不是假設。
- 本規格依賴的 r5-engine 修正尚未合併。
