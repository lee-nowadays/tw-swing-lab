# 1 月重新驗證策略

main 上的回測結果（`results/backtest.json`）和策略設定（`config/strategy.json`）從 12 月起凍結，資料到 2026-12-17。
1 月用新資料重跑一次，看策略還站不站得住，再決定要不要換數字。

## 已經準備好的

- 每週日 02:00 和 09:00「下載資料」會自動補抓新資料、重存加密的完整資料庫（保留 90 天），1 月時資料會是新的。第一次通常抓不完，第二次接著抓完；第二次也沒抓完會變紅。
- 00631L 也一起更新。0050 或 00631L 比加權指數少超過 3 個交易日時，「回測」會停下來說是哪一檔、停在哪天。
- 12 月的完整資料庫有很多個股缺 12/17（那天下午開始抓，個股還沒公布），1 月會自動補上。個股的數字會因為補了這一天和 12 月有一點點不同，不是規則變了。
- 回測流程在 main 以外的分支跑時，會把新結果和 main 凍結的結果並排比較（`scripts/compare_backtest.py`），寫在那次執行的摘要裡。
- `results/backtest.json` 的 `etf_search`（ETF 規則搜尋的明細，網站沒有顯示）12 月那份有算錯的列：換檔那天舊的那檔停牌，賣掉的錢一直沒投入。只會出現在「跌破換成 0050」的規則、而且換檔剛好碰到停牌。最明顯的是 120 日線上下 2%：2022 年後 3.7%，旁邊幾條是 26%～33%；10 日線上下 2% 的 19.9% 也可能偏低。程式 12/25 改好了，重跑後才會更正，這兩列新舊不要拿來比。正在用的 200 日線上下 2%、組合表和配法比較都沒碰到，不受影響。
- 重跑時 91 開頭的存託憑證一律不算普通股（以前產業別空白的會漏進來，多半是已下市的）。如果以前有混進成交值前 250 名，個股的數字會有一點點不同。
- **重跑改用修正後的算法**（12/25 決定）：分支名稱是 `revalidate-` 開頭時，「回測」自動加 `--corrected`，整套（主表、對照表、參數搜尋、0050 基準、配法比較）都用修正後的，不用另外勾選。main 和其他分支照舊用修正前的，網站現在的數字不變。修正的是：
  - 下市的個股在下市日出場，不再一直占著格子；個股均線只算有成交的日子；買進時現金不會變成負的（`R5_FIXES`）
  - 換檔那天舊的那檔停牌，等賣掉再買新的，錢不會一直擺在現金
  - 這兩樣每天的模擬帳戶早就在用，只有回測和「回測對照組合」還是舊的
- 結論只有兩種：「站得住」（正式在用的 ETF 換檔規則**樣本外（2022 年以後）**夏普不低於一直拿 0050，而且設定沒變），或「要人看」並列出哪一條沒過。
- 只看樣本外：2015～2021 是當初挑規則的年份，拿來判斷幾乎一定過（12/23 審查）。照 12/17 凍結的數字，樣本外 ETF 換檔規則夏普 0.90、0050 0.95，現在就是「要人看」。

## 1 月要做的

1. 看最近一次週日的「下載資料」：綠燈，而且摘要寫「資料庫已加密壓縮」、日K 最後一天是 1 月的交易日。寫「還沒抓完」的不算（不管什麼顏色），等下一次或勾「補抓新資料」再跑。
2. 從 main 開一個分支，名稱用 `revalidate-2027-01`（一定要 `revalidate-` 開頭，才會用修正後的算法），在 Actions 的「回測」選這個分支手動執行。一次只按一個：先等 main 自動跑的那次結束；被取消就再按一次。
   （在自己電腦跑要先用 `MARKET_KEY=… bash scripts/market_data.sh open` 解開行情檔、把完整資料庫解壓到 `data/twswing.sqlite`：`python -m twswing.research.backtest --db data/twswing.sqlite --corrected`，再 `python -m twswing.research.allocations --db data/twswing.sqlite --corrected`。比較表要自己跑 `scripts/compare_backtest.py`。）
3. 看那次執行摘要最下面的比較表和結論，讀法見下一節。先確認有一行「算法：修正前 → 修正後」；寫「修正前 → 修正前」就是分支名稱不對，重來。
4. 「站得住」：照「換數字那一次要一起改的」做完，把分支的 `results/backtest.json`、`config/strategy.json`、`results/allocations.json`、`frontend/src/plans.json` 併進 main，網站數字換成新的。「回測」自己推的那個 commit 不會跑測試，要再推一個 commit，測試過了才併。
   「要人看」：先不併，把比較表拿出來討論。

## 比較表怎麼看

12 月凍結的那份是修正前的算法、資料到 12/17；新的是修正後的算法、資料到 1 月。兩件事一起變了，要分開看：

- **ETF 換檔規則、一直拿 0050、舊規則（全拿 00631L）**：不該跟著算法變（12 月的資料兩種算法一字不差）。新舊差別只會來自多出來的幾個星期。真的變很多，先查資料，再查這段期間換檔有沒有碰到停牌（`fills_skipped` 裡有 `sell_no_open`）。「站得住／要人看」只看這幾列，所以換算法不會影響結論。
- **核心加衛星、新高突破**：歷史數字一定會變，變好變壞都有可能，主要是下市股票的處理。不能解讀成「策略變好或變差」，也不要拿新舊的差去調參數；型態和參數照舊凍結。
- 想知道個股的差別有多少是算法、多少是新資料：另外開一個**不是** `revalidate-` 開頭的分支（例如 `check-old-engine`）再跑一次「回測」，那份是修正前的算法配新資料。它和 12 月比是新資料的影響，和 `revalidate-` 那份比是算法的影響。看完刪掉，不要合併。
- `rechecks`（法人重驗）沿用原來的，這次不會重算。

## 換數字那一次要一起改的

都放在同一個合併裡，網站的回測數字和每天的「回測對照組合」才會是同一套算法。結論是「要人看」、先不換數字時，這一節全部不做。

1. 結果檔：`results/backtest.json`、`config/strategy.json`、`results/allocations.json`、`frontend/src/plans.json`。網站「回測數字是用哪一版算法算的」那句會照結果檔自動換。
2. 每天的「回測對照組合」跟著換（這是預設值唯一要換的時間點；以前寫的「等 r5_recheck 判定後再換」作廢，那支程式 12/23 已經拿掉、不會有結論）：
   - `src/twswing/sim/engine.py`：`DEFAULT_FIXES = R5_FIXES`，旁邊和檔頭提到 r5_recheck 的說明一起改掉
   - `src/twswing/sim/portfolios.py` 的 `engine_for`：傳給 `Engine` 的最後加上 `hold_buy_when_sell_blocked=True`，`Context` 的說明一起改
   - 對照組合從換的那天起用新算法往前跑，以前的淨值不重算。模擬帳戶和每天的候選本來就明確用修正後的，不會變
   - 這兩個檔在前瞻檢查登記的程式清單上：如果那時已經登記，照 `docs/r6/spec-v3.md` 2.3 用登記的版本和新的版本各重跑一次，確認模擬帳戶的帳本一樣
3. 換完之後預設就是修正後的，暫時的開關可以拿掉：`research/backtest.py` 的 `--corrected`、`CorrectedContext`、`_WaitForSale`（`_play` 改回直接呼叫 `run_portfolio`），`research/allocations.py` 的 `--corrected`，`backtest.yml` 的 `CORRECTED`，還有 `tests/test_hc_five_back_corrected.py`。

### 會變紅、要一起更新的測試

12/25 用編的結果檔試換過一次，清單如下。前四支核對的是 12 月凍結的那份，讓它們改認一份留底就好，不用重寫（`data/market` 的行情停在 12/16，沒辦法重算到 1 月）：

```
git show c30046a:results/backtest.json > tests/fixtures/backtest-2026-12.json
sed -i 's#"results" / "backtest.json"#"tests" / "fixtures" / "backtest-2026-12.json"#' \
  tests/test_r5_regression.py tests/test_r5_raw_judgement.py tests/test_compare_backtest.py tests/test_r7_site.py
```

- `tests/test_r5_regression.py`：這樣它繼續保證「引擎不管哪一版，ETF 規則和 0050 都算得出 12 月公布的數字」，兩種算法都還會跑
- `tests/test_r5_raw_judgement.py`、`tests/test_compare_backtest.py`、`tests/test_r7_site.py`：同樣是拿 12 月那份當例子
- `tests/test_r5_default_fixes.py`（三支）、`tests/test_r5_ma_traded.py::test_context_follows_fixes`、`tests/test_r5_small_fixes.py::test_cash_never_goes_negative` 沒給開關的那一組：預設從修正前改成修正後，把預期值跟著改
- `tests/test_hc_halt_search.py::test_published_etf_group_never_met_a_halted_sell`：它在提醒「一般路徑還沒開停牌那一項」。第 2 點做完就開了，刪掉這支

模擬帳戶、前瞻檢查、每日更新都不受影響；只有網站上回測相關的數字和「回測對照組合」會換。
