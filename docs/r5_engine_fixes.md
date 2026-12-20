# 第五輪引擎修正：改了什麼、1 月怎麼跑

判定規則在 `docs/r5_recheck_registration.md`（事前登記，先單獨 commit）。這份只說明程式和 1 月的步驟。

## 修正和開關

| 項目 | 程式 | 開關／預設 | 關掉的方法（變動歸因表用） |
|---|---|---|---|
| F1 下市出場（只處理下市日以前買的；下市日當天還有開盤價的不算正式下市，不強制出場、記 delist_still_trading） | Engine.exit_delisted；Panel.delisted 從 stocks.delisted_on 讀 | 見下面 | `Fixes(delist_exit=False)` |
| F2 均線只算有成交的日子 | Features.ma | 見下面 | `Fixes(ma_traded_days=False)` |
| F6 現金不變負 | Engine 買進往下扣股數 | 見下面 | `Fixes(cash_floor=False)` |
| F3a 零股用實際股數 | Costs.odd_lot／real_odd、Book.real_factor | 跟著成本：odd_lot_extra > 0 才有差 | 用引擎預設成本（零股不加收） |
| 兩張委託各收最低手續費 | Costs.odd_lot_separate_order | 關（判定成本、模擬帳戶開） | — |
| F3b 2020-10-26 以前零股盤後 | Engine(odd_fill="after_hours_before_2020") | 關 | 預設 "open" |
| F4a/b/c 模擬帳戶除權息 | Engine.apply_actions、check_catch_up；sim.paper.run_account_daily | 開（只有每天往前跑才有） | — |
| F7 判定用 raw | backtest._val 等 | 開 | — |
| N1 重驗直接決定去留 | research/r5_recheck.py；StrategyConfig.removed_by_recheck | — | — |
| N2 模擬帳戶共識成本 | sim.paper.PAPER_COSTS；帳本指紋 sim.paper.ledger_fingerprint（策略設定＋PAPER_COSTS＋引擎開關），切換日自動記進 config_history | 開 | — |

`LEGACY_FIXES`（sim/engine.py）是三個開關全關，就是修正前的引擎；`R5_FIXES` 是登記的全開。`Context(panel, cfg, fixes)` 帶著走。

F1／F2／F6 誰用哪一套（分析師程式審查第 3 點）：

| 路徑 | 用的開關 |
|---|---|
| 一般回測（`backtest.run`／`backtest --db`，寫 results/backtest.json）、網站「模擬組合」（daily.step_portfolios） | 沒給 fixes → `DEFAULT_FIXES`，**r5_recheck 判定前 = LEGACY_FIXES**；結果檔記 `engine_fixes` |
| 模擬帳戶（E9 前瞻紀錄）、每天網站的個股候選 | `FORWARD_FIXES`（= R5_FIXES），web/daily.py 明確傳；跟 N2 成本同一天切換 |
| r5_recheck、r5_diagnostics | 明確用 `R5_FIXES`／`LEGACY_FIXES`；check_registration 比對登記的 F1／F2／F6 |
| 法人連續買超重驗（`backtest --recheck institutional`） | 判定明確用 `R5_FIXES`（`backtest.RECHECK_FIXES`，r5 登記 out_of_scope 補句），不走 DEFAULT_FIXES，判定前後跑都一樣；另跑 `LEGACY_FIXES` 只報告（`legacy_engine_report_only`），跟移除時的數字（`removal_snapshot`）放在一起；結果記 `engine_fixes` |

`Fixes()` 的預設值（全開）不改。r5_recheck 判定完、歸因表出來後，用一個 commit 把 `DEFAULT_FIXES` 改成 `R5_FIXES`
（連同 tests/test_r5_default_fixes.py）並重跑公布。回歸測試（tests/test_r5_regression.py）兩種預設都跑。

## 1 月的步驟（有資料庫以後）

1. 診斷（不算績效）：`python -m twswing.research.r5_diagnostics --db data/twswing.sqlite` → `results/r5_diagnostics.json`
   - F1 卡住的部位、F2 舊均線缺值的持有天數和進場訊號差幾格、F5 沒有除權息資料又有異常跳動或停牌的持有期間、零股比例、處置股的表
   - 看 F5 的結果決定要不要擴大除權息下載範圍（要的話先補資料再往下）
2. 重驗：`python -m twswing.research.r5_recheck --db data/twswing.sqlite` → `results/r5_recheck.json`
   - 照登記判定；移除時會改 `config/strategy.json`（removed_by_recheck），`twswing/status.py` 要人照結果改
3. 判定後一個 commit 把 `DEFAULT_FIXES` 改成 `R5_FIXES`，再跑一般回測（`python -m twswing.research.backtest --db ...`），網站數字換成修正後的引擎（變動對得到歸因表）。
4. 法人連續買超重驗（`--recheck institutional`）在 F3a 之後才跑；成本照 r3 登記的 RECHECK_COSTS
   （不加「兩張委託各收最低手續費」：r3 登記的成本不動，要看只另外報告）。引擎明確用 R5_FIXES；
   結果另有 LEGACY_FIXES 只報告的一組和移除時的數字：R5 對 LEGACY＝引擎修正的差，LEGACY 對移除時＝補完的法人資料（和成本：移除時是 6 折、零股不加收）的差。

## 已知還沒處理

- 網站資料庫的 stocks 表沒有 delisted_on，模擬帳戶碰不到 F1（持股下市會一直卡著）；要加欄位得改正式資料庫的 schema。
- 處置股、注意股：資料庫沒有表就照舊列為已知偏差。

## 合併時要寫進變更紀錄的

- F7：一般分流（模擬實驗／移除）的原因文字格式變了：獲利因子印到小數 3 位、年化印到小數 2 位百分比（判定改用不四捨五入的數字），網站「策略回測」頁顯示的原因會跟著變。
- 第 3 點：r5_recheck 判定前一般回測和網站模擬組合仍是修正前的引擎（results/backtest.json 有 engine_fixes）；模擬帳戶和每天候選從合併那天起用修正後的引擎，帳本 config_history 自動記切換日。
- 模擬帳戶除權息（web/paper.step，57f7308）：原本補跑起點讀帳戶狀態最上層的 last_date（不存在，永遠是 None），since 一律等於當天，除權息查詢是「date > 當天 且 ≤ 當天」，**每天都查不到，不只補跑**：從模擬帳戶開始到合併前，帳戶持股遇到除權息日一律沒處理（現金股利沒入帳、分割減資沒調股數、停損和掛單停損沒跟著還原；0050 有配息，基準帳戶也一樣漏）；補跑好幾天時也不會逐日重建。改看 updated_on（跟 step_portfolios 一樣）後，F4a／F4b／F4c 在網站上才真的生效：**合併後每個除權息日都會處理**，不是只有補跑跨過除權息日的時候。網站層的除息測試在 tests/test_paper_web.py（逐日跑、一次補跑各一個）。
- 給 E9：合併前的模擬帳戶紀錄沒處理任何除權息、分割減資。那段的淨值少算了股利（除息日淨值掉下去、現金沒進來，報酬偏低），持股有停損的除權息日可能被誤停損，遇到分割減資的股數和淨值是錯的。解讀 E9 時用 config_history 分段：合併那天換引擎（F1／F2／F6）和成本（N2），帳本指紋會換、多一筆 {"from": 切換日, …}，那天以前的紀錄不能直接跟以後接起來比，要嘛只用切換日以後的，要嘛另外說明前一段的偏差（方向：少算股利、可能多誤停損）。
- 帳本切換日：指紋換了時 config_history 的 from 記這次補跑的第一天（sim.ledger_switch_day），不是最後一天。
- 法人連續買超重驗（`--recheck institutional`）判定用 R5_FIXES，結果另有 legacy_engine_report_only、removal_snapshot（只報告）。
- web 層（paper.step、daily.step_portfolios、daily.compute_and_store 的接線）本機只過 py_compile 和讀原始碼的測試：合併前、1 月 Actions 恢復前要在有 fastapi／sqlalchemy 的環境跑一次 web 測試（test_paper_web、test_web 等）。
