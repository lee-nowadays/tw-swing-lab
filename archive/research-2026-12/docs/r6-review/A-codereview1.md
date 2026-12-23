# 第六輪：forward.py 第一批實作審查 — 分析師 A（程式第 1 次）

對象：wt-r6 分支 r6-forward commit bf4d803（`src/twswing/forward.py`、`tests/test_forward.py`）。對照 spec-v3.md、spec-v3-addendum.md（M1～M3）、A-review3.md。
做法：逐函式讀；在 /tmp 用合成資料探測（只讀 wt-r6）；在 /tmp/r6mut 複本做 87 個單點改壞，各跑 `python -m pytest tests/test_forward.py -q`。原版 108 passed。
wt-r6 沒改；工作樹另有未追蹤的 `forward_replay.py`、`scripts/r6_closure_probe.py`、`tests/r4_u1_exposure_ref.py`，不在 bf4d803，本次沒審。

---

## 一、嚴重

**S1　C4（QLD 晉升的關鍵閘門）沒綁登記檔，缺資料時往寬鬆走。**
`e9_verdict` 直接採用呼叫端給的 `ExecCheck`，不核對 `tol`、`rule`、`ci_level` 是否等於 `reg.thresholds.c4_tol／c4_rule／c4_ci_level`，也不核對 `is_new` 和 `track` 是否一致；`sources` 用 `reg.get("sources", {})` 帶預設值。探測結果：
- `exec_check(..., tol=0.01)`、平均絕對差 0.4% → QLD **pass**（登記檔寫 0.1%）。違反 3.0「門檻一律從登記檔讀、程式無預設值」。
- 新進 QLD、0 筆整股成交，但 `exec_check(..., is_new=False)` → **pass**（D7 應不過）。
- 登記檔沒有 `sources` → 當成可驗 → **pass**（D8：指不出來源 → 最多 undetermined、不會 pass）。
改：`e9_verdict` 收原始 fills／official_open，自己從 reg 讀 tol、rule、ci_level，`is_new` 由 `track` 推，`sources[exp_id]` 用 `_need`（缺 → RegistrationError）；`e9_type＝etf` 而來源不是登記檔指名的非同源來源 → 一律 unverified。

**S2　E9 判定沒把交易、E10 觸發限在窗內（偷看 T_end 之後）。**
`e9_verdict` 把 nav 切到 `win.days`，卻原樣收 `trades`、`e10_triggers`；判定本來就在 T_end 後最多 20 個交易日的寬限期內跑，呼叫端用 `asof` 當 `round_trips` 的 end 很自然。探測：32 筆出場日 2027-07-15（T_end 6/18 之後）→ C3 數到 32、**pass**。T_end 後的 E10 觸發則讓 C9 不過（方向雖嚴，但也是窗外資料）。改壞 LA9（`round_trips` 不限 end）也沒被抓到。
改：`e9_verdict` 內拒收 `exit_date > win.end` 的已平倉（或 `LookAheadError`）、`open_at_end` 只認窗末估值、`e10_triggers` 只取 `date ≤ win.end`；加測試。

---

## 二、中

- **M-a　C10 沒資料 → undetermined**（`c10_ok=None`，退回後恢復）。3.3 寫明 undetermined 只來自 R 本身或 C4 第 2 步；D10 也說網站差異不進 E9。C10 必要但沒證據 → 應 **fail**（D7 精神）或直接報錯，不能多開一個 undetermined 來源。
- **M-b　只有零股成交 → n＝0 → 當「沒有成交」**：退回後恢復 → C4 **pass**；新進 → fail 但理由寫錯。有成交只是全未驗，應走「未驗」或另立「零股未驗」，不能套 adv3 2.3「沒換檔就沒有可錯的成交」。
- **M-c　`live_run_check` 條件 2 被截在 `window_end`**。M2 的情境（修正版 5/1 才上線）streak 最多 35、永遠到不了 60；QLD「晉升前另跑滿 60 日」也算不到。條件 1 照窗內算；條件 2 應可延伸到窗後（只影響晉升前置，不進 E9）。
- **M-d　`reconcile` 的已知原因是任意字串**：除 `engine_unfixed` 外什麼標籤都能排除差異。2.2 只列三種（除權息資料晚到、資料源差異、改本金）；改白名單、由登記檔讀。
- **M-e　`ledger_sha` 正規化不完整**：2.4 每天欄位 `unit_nav`、`peak`、`dd`、`exposure`、`bench_nav`、`excess_cum` 都是浮點、不在三張表 → 直接 ForwardError，正式 R 帳本算不出 sha；1 月補就是改 judge_lock 和已簽的 2.1。登記前補「比率欄位到 1e-8」或明定只雜湊哪些欄。另 `round()` 對 0.125 給 0.12，和「四捨五入」不同（不影響穩定性，改 Decimal ROUND_HALF_UP 或改規格字）。
- **M-f　測試缺口（judge_lock 登記前要補）**：只准改嚴的 down 方向、方向表條目、門檻刪欄位都沒測（STR1/3/7/8）；拒收 T0 後資料有三處沒測（LA1～3）；`stricter` 的 undetermined／fail 先後、連動無法判定、C8 第二基準、C3 不數未平倉、登記 sha 全碼比對、`require_frozen` 的 oc_sha 都沒測。見第四節。
- **M-g　`amendment_ok(direction_table=…)` 由呼叫端傳表**：傳一張寬鬆表就能過。內部固定用 `DIRECTION_TABLE`，參數拿掉或只准等於常數。

---

## 三、輕

- L1　`proposed_status` 值 `promotion_review`、`live_half` 不在 status.py 四類；`etf_recovery` 沒過也給 `removed`（規格沒寫退回中的 etf 沒過要移除）。
- L2　`plain_text` 寫死「新的 6 個月資料」「最近 12 個月」：D1 改 12 個月時白話會錯，應從 reg 帶。
- L3　事件 `thresholds` 一律 None（5.3 要記）。
- L4　`oc_trade_level` 只在 item 有 `exit_date` 鍵時才查、窗只在有 `end` 時才查；`fresh_start_windows` 出場日 None 就略過。缺鍵應報錯。
- L5　規格 4.2 方向表「C6 倍數 ↑」在 `literal` 規則且基準為負時其實是改鬆；D6 已簽（u1_ratio 下基準 ≤ 0 不看倍數），只記 known_biases。
- L6　`composite_nav` 以第一列當 T0，呼叫端要先切到 T0。
- L7　`days_since_end` 的定義（T_end 之後的交易日數、不含 T_end）要寫進 docstring，否則 `>= 20` 會差一天。

---

## 四、交易員的判斷點

| 判斷 | 表態 |
|---|---|
| `proposed_status` 命名 | 同意欄名（照 5.1）；值要對齊 status.py（L1） |
| C4 未驗、但其他必要條件不過 → fail | 同意：undetermined 只在「本來可能過」時才有意義；fail 較嚴 |
| breakout 無法判定 → core_satellite 最多無法判定 | 同意：規格只寫「沒過→沒過」，取未知是最嚴且不越權；core_satellite 自己的不過仍優先。但沒測試（E9i） |
| `event_id` 不含 `detected_on` | 同意：內容 hash 才能重跑冪等；`detected_on` 仍留在紀錄。沒測試（EV1）可接受 |
| 第 20 個交易日用 `>=` | 同意，前提是 L7 的計數定義寫死 |
| C10 沒資料 → undetermined | **不同意**（M-a） |
| `stricter`：pass < undetermined < fail | 同意；要補測試（C2b） |
| 0 筆、來源 unverifiable → 新進 fail | 同意（D7 優先，比 undetermined 嚴） |
| `r_fix_ok` 測試資料 ≤ T0 算「T0 前」 | 同意（T0 收盤登記時已公開） |
| 即時運行條件 2 限窗內 | **不同意**（M-c） |

---

## 五、改壞測試（/tmp/r6mut，每次只改一處）

87 處中 **55 抓到、32 沒抓到**。

| id | 類別 | 改壞 | 結果 |
|---|---|---|---|
| PF1 | PF | C5：PF 無值當過 | 抓到 |
| PF2 | PF | C5 `≥` 改 `>` | **沒抓到** |
| PF3 | PF | PF 不含 open_at_end | 抓到 |
| PF4 | PF | 無虧損有獲利回 None | 抓到 |
| PF5 | PF | 滾動 PF 觸發改 `≤ pf_min` | **沒抓到** |
| PF6 | PF | 已平倉 `> min_trades` 才判 | 抓到 |
| PF7 | PF | 滾動窗起點不夾 T0 | 抓到 |
| DD1 | 跌幅 | 等於線也觸發 | 抓到 |
| DD2 | 跌幅 | 線＝−100% 不標不可能 | 抓到 |
| DD3 | 跌幅 | 線不乘 dd_mult | 抓到 |
| DD4 | 跌幅 | 高點從 T0 前歷史算 | **沒抓到** |
| DD5 | 跌幅 | 回測 MDD 取最淺 | 抓到 |
| LAG1 | 落後 | (a) 剛好 −pp 算落後 | 抓到 |
| LAG2 | 落後 | (a) `> months` 才觸發 | 抓到 |
| LAG3 | 落後 | (a) 不連續也累計 | 抓到 |
| LAG4 | 落後 | (b) 剛好 −pp 觸發 | **沒抓到** |
| LAG5 | 落後 | excess_roll6 不要求 m₆ ≥ T0 | 抓到 |
| LAG6 | 落後 | m₆ 少一個月 | 抓到 |
| LAG7 | 落後 | 只看第一個基準 | 抓到 |
| HALF1 | 半數 | 基準 ≤ 0 仍打折 | 抓到 |
| HALF2 | 半數 | 基準＝0 走打折分支 | **沒抓到** |
| HALF3 | 半數 | C4 已驗剛好一半 → 未驗 | 抓到 |
| HALF4 | 半數 | C4 已驗門檻改 1/3 | 抓到 |
| E9a | E9 | C3 `≥` 改 `>` | **沒抓到** |
| E9b | E9 | C3 數到未平倉 | **沒抓到** |
| E9c | E9 | C7 `≥` 改 `>` | **沒抓到** |
| E9d | E9 | C8 只比第一個基準（漏 comp） | **沒抓到** |
| E9e | E9 | C9 不看 E10 | 抓到 |
| E9f | E9 | 未驗優先於不過 | 抓到 |
| E9g | E9 | C4 未驗當過 | 抓到 |
| E9h | E9 | QLD unverifiable 不降級 | 抓到 |
| E9i | E9 | 連動：breakout 無法判定時 core_satellite 當過 | **沒抓到** |
| E9j | E9 | 恢復欄不查 etf_type | 抓到 |
| E9k | E9 | e9_type 缺時當 etf | 抓到 |
| E9l | E9 | 寬限 `≥` 改 `>` | 抓到 |
| E9m | E9 | C2 broken 不擋 | 抓到 |
| E9n | E9 | D11 原因句條件放寬 | **沒抓到** |
| E10a | E10 | 單一實際下單仍設跌幅線 | 抓到 |
| E10b | E10 | 模擬實驗 lag (b) 不設 T0 下限 | 抓到 |
| STR1 | 只准改嚴 | 方向表 lag_months 改 up | **沒抓到** |
| STR2 | 只准改嚴 | up 方向比較反了 | 抓到 |
| STR3 | 只准改嚴 | down 方向允許調高（lag_pp、dd_mult、min_trades 可放鬆） | **沒抓到** |
| STR4 | 只准改嚴 | 表外門檻准改 | 抓到 |
| STR5 | 只准改嚴 | fill-once 可再改 | 抓到 |
| STR6 | 只准改嚴 | 基準可減 | 抓到 |
| STR7 | 只准改嚴 | 門檻欄位准刪 | **沒抓到** |
| STR8 | 只准改嚴 | 方向表 dd_mult 改 up | **沒抓到** |
| LA1 | 拒收 T0 後 | fresh_start_windows 不查出場日 | **沒抓到** |
| LA2 | 拒收 T0 後 | fresh_start_windows 不查基準 | **沒抓到** |
| LA3 | 拒收 T0 後 | u1_style 不查基準 | **沒抓到** |
| LA4 | 拒收 T0 後 | oc_trade_level 不查交易池 | 抓到 |
| LA5 | 拒收 T0 後 | oc_trade_level 不查窗終點 | 抓到 |
| LA6 | 拒收 T0 後 | assert_through 只比到月 | 抓到 |
| LA7 | 拒收 T0 後 | oc_window_level 不查淨值 | 抓到 |
| LA8 | 拒收 T0 後 | window_starts 不查終點 | 抓到 |
| LA9 | 拒收 T0 後 | round_trips 收 end 之後成交 | **沒抓到** |
| SHA1 | ledger_sha | 不含 fills | **沒抓到** |
| SHA2 | ledger_sha | 金額到 0.1 | 抓到 |
| SHA3 | ledger_sha | 不排序 | 抓到 |
| SHA4 | ledger_sha | 價格到 0.01 | **沒抓到** |
| SHA5 | ledger_sha | 未列浮點欄位不報錯 | 抓到 |
| C2a | 較嚴 | stricter 取較鬆 | 抓到 |
| C2b | 較嚴 | undetermined 比 fail 嚴 | **沒抓到** |
| C2c | c2 | 快照變了不算 broken | 抓到 |
| C2d | 較嚴 | e9_two_versions 一律用鎖定版 | 抓到 |
| C2e | 較嚴 | resolve_r_fix 不合格取鎖定版 | 抓到 |
| RF1 | M3 | 測試資料可晚於 T0 | 抓到 |
| RF2 | M3 | commit＝首次使用也算早於 | **沒抓到** |
| REG1 | 登記 sha | 只比前 16 碼 | **沒抓到** |
| REG2 | 凍結 | require_frozen 不查 oc_sha | **沒抓到** |
| FRZ1 | 凍結 | 只擋 status 檔 | 抓到 |
| LIVE1 | 即時運行 | 比例用 `>` | 抓到 |
| LIVE2 | 即時運行 | 補跑天算即時 | 抓到 |
| LIVE3 | 即時運行 | M2 不從修正版起算 | 抓到 |
| LIVE4 | 即時運行 | run_at＝deadline 算即時 | **沒抓到** |
| REC1 | 對帳 | engine_unfixed 可排除 | 抓到 |
| EX1 | C4 | d12 區間只要一端在內 | **沒抓到** |
| EX2 | C4 | 零股混進平均 | 抓到 |
| EX3 | C4 | 0 筆新進也過 | 抓到 |
| EX4 | C4 | 賣方滑價方向反 | 抓到 |
| WIN1 | 期間 | T_end 休市取之後 | 抓到 |
| RT1 | 交易 | 除息日當天買也領息 | **沒抓到** |
| RT2 | 交易 | 窗末未平倉不扣賣出成本 | 抓到 |
| EV1 | 事件 | event_id 含 detected_on | **沒抓到**（設計選擇，可接受） |
| OC1 | 作業特性 | 各 p 不重設種子 | **沒抓到** |
| OC2 | 作業特性 | H0 不扣 c（H0＝H1） | **沒抓到** |
| PROP1 | 輸出 | E9 未最終也給 proposed_status | **沒抓到** |

指定重點的結果：PF（2/7 沒抓到，都是邊界）、跌幅（DD4）、落後（LAG4）、半數規則（HALF2 邊界）、E9 各條（E9a～d、i、n）、E10（全抓到）、只准改嚴（STR1/3/7/8，**最危險是 STR3**：lag_pp 0.15→0.20、dd_mult 1.5→2.0 都會被當成合格修訂）、拒收 T0 後資料（LA1～3、LA9）、ledger_sha（SHA1：fills 不進 sha 測不出）、c2/較嚴（C2b）。

---

## 六、簽核前要做

1. S1、S2 改完並各加測試。
2. M-a～M-e 改完；M-f 列的沒抓到項目各補一個會失敗的測試（至少 STR1/3/7/8、LA1～3、LA9、SHA1、C2b、E9b、E9d、E9i、REG1、REG2、OC2）。
3. 重跑本表，沒抓到的只剩可接受的（EV1）和純邊界（各 `≥／>` 至少各補一個剛好等於的案例）。

簽核：不同意（2 項嚴重）
