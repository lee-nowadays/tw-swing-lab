# 第五輪引擎修正：改了什麼、1 月怎麼跑

判定規則在 `docs/r5_recheck_registration.md`（事前登記，先單獨 commit）。這份只說明程式和 1 月的步驟。

## 修正和開關

| 項目 | 程式 | 預設 | 關掉的方法（變動歸因表用） |
|---|---|---|---|
| F1 下市出場 | Engine.exit_delisted；Panel.delisted 從 stocks.delisted_on 讀 | 開 | `Fixes(delist_exit=False)` |
| F2 均線只算有成交的日子 | Features.ma | 開 | `Fixes(ma_traded_days=False)` |
| F6 現金不變負 | Engine 買進往下扣股數 | 開 | `Fixes(cash_floor=False)` |
| F3a 零股用實際股數 | Costs.odd_lot／real_odd、Book.real_factor | 跟著成本：odd_lot_extra > 0 才有差 | 用引擎預設成本（零股不加收） |
| 兩張委託各收最低手續費 | Costs.odd_lot_separate_order | 關（判定成本、模擬帳戶開） | — |
| F3b 2020-10-26 以前零股盤後 | Engine(odd_fill="after_hours_before_2020") | 關 | 預設 "open" |
| F4a/b/c 模擬帳戶除權息 | Engine.apply_actions、check_catch_up；sim.paper.run_account_daily | 開（只有每天往前跑才有） | — |
| F7 判定用 raw | backtest._val 等 | 開 | — |
| N1 重驗直接決定去留 | research/r5_recheck.py；StrategyConfig.removed_by_recheck | — | — |
| N2 模擬帳戶共識成本 | sim.paper.PAPER_COSTS | 開 | — |

`LEGACY_FIXES`（sim/engine.py）是三個開關全關，就是修正前的引擎。`Context(panel, cfg, fixes)` 帶著走。

## 1 月的步驟（有資料庫以後）

1. 診斷（不算績效）：`python -m twswing.research.r5_diagnostics --db data/twswing.sqlite` → `results/r5_diagnostics.json`
   - F1 卡住的部位、F2 舊均線缺值的持有天數和進場訊號差幾格、F5 沒有除權息資料又有異常跳動或停牌的持有期間、零股比例、處置股的表
   - 看 F5 的結果決定要不要擴大除權息下載範圍（要的話先補資料再往下）
2. 重驗：`python -m twswing.research.r5_recheck --db data/twswing.sqlite` → `results/r5_recheck.json`
   - 照登記判定；移除時會改 `config/strategy.json`（removed_by_recheck），`twswing/status.py` 要人照結果改
3. 一般回測照舊跑（`python -m twswing.research.backtest --db ...`），網站數字換成修正後的引擎。
4. 法人連續買超重驗（`--recheck institutional`）在 F3a 之後才跑；成本照 r3 登記的 RECHECK_COSTS
   （要不要加「兩張委託各收最低手續費」請分析師決定）。

## 已知還沒處理

- 網站資料庫的 stocks 表沒有 delisted_on，模擬帳戶碰不到 F1（持股下市會一直卡著）；要加欄位得改正式資料庫的 schema。
- 模擬帳戶改用共識成本（N2）的切換日沒有記在帳本（config_history 只記策略設定）。
- 處置股、注意股：資料庫沒有表就照舊列為已知偏差。
