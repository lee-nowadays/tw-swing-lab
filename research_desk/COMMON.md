# 法人交易台角度的策略研究：共同約定（2026-12-23）

六個研究員各自從一個交易台的角度找策略，在該交易台實際會有的風控限制下回測。
每個研究員只寫自己的資料夾 `research_desk/<desk>/`。

## 每個資料夾要有
- `SPEC.md`：**先寫、後跑**。列出所有考慮過的策略（含測不了的），每個寫：交易台為什麼做、
  確切規則、參數（跑之前就固定；若做鄰近參數檢查，全部格子都要列出結果）、風控限制、
  需要的資料/工具、散戶能不能做（融券、期貨、盤中、選擇權）、狀態（本機測／Actions 測／測不了＋原因）。
- 程式：本機能跑的 `local_*.py`；需要全市場台股資料庫的 `actions_*.py`（參數固定為
  `<twswing.sqlite> <repo_root> <out.json>`，只輸出彙總數字，不能輸出個股價格明細）。
- `results_local.json`（本機結果）、Actions 跑完會有 `results_actions.json`。
- `REPORT.md`：結果表（全期/IS/OOS 的年化、最大跌幅、Sharpe、交易次數/年、在場時間、成本加倍年化、
  風控觸發次數）＋結論＋和基準比較。

## 共同設定
- 引擎：`research_traders/engine.py`（訊號收盤算、隔天開盤成交；成本、IS ≤2021、OOS ≥2022）。
- 台股 ETF/指數 2016 起；台股個股 2015-06 起（全市場研究資料庫，只能在 Actions 跑）；美股 2001 起。
- 台股個股成本：手續費 0.1425%×0.6 每邊、證交稅賣 0.3%、每邊滑價 0.1%；當沖證交稅 0.15%。
  融券/借券（放空）：年費 1.5%＋融券手續費 0.08%，並註明散戶限制。期貨代理：每邊 0.02%。
- 基準（自己在同期間重算一次）：0050 抱著、網站台股規則（加權指數 200 日線 ±2% 帶寬切換 00631L/0050）、
  QQQ 抱著、QQQ 200 日線。
- 風險數字：除了年化/跌幅/Sharpe，另報 95% 單日歷史 VaR、最差月、風控規則觸發次數。

## 資料
- 本機：`data/market/prices.csv`（0050、00631L、^TWII 等原始價＋`corporate_actions.csv`）、
  `data/market/us_prices.csv`、`research_new/data/usdtwd.csv`（FRED DEXTAUS）、
  `/home/claude/usdata/etf.csv.gz`、`rates.csv.gz`（research/us-data 分支）、`stocks_0*.csv.gz`（S&P 500 歷史成份股，有存活者偏差）。
- Actions：加密研究資料庫（prices 全市場含下市、institutional 外資/投信/自營買賣超、month_revenue、corporate_actions、stocks 產業別）。
- 沒有：期貨、選擇權、盤中、融資融券餘額、借券、財報、ETF 淨值。
