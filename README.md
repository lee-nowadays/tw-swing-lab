# tw-swing-lab

台股資料庫。用 FinMind 下載 2015 年起的台股歷史資料，存成 SQLite。

原本的策略模擬交易系統已在 2026-12-17 停止，排程與 Discord 通知都拿掉了。策略的規則、回測與模擬結果記錄在 [archive/STRATEGY_RECORD.md](archive/STRATEGY_RECORD.md)，原本的文件與模擬帳戶在 `archive/`。

## 有哪些資料

| 資料 | 來源（FinMind 資料集） | 範圍 |
|---|---|---|
| 股票清單、下市櫃名單、交易日曆 | TaiwanStockInfo、TaiwanStockDelisting、TaiwanStockTradingDate | 全部 |
| 日K（含加權指數 TAIEX、0050） | TaiwanStockPrice | 2015 年後曾上市櫃的普通股（含已下市） |
| 除權息、減資、分割與面額變更 | TaiwanStockDividendResult 等 | 曾進入成交值前 200 名的股票 |
| 三大法人買賣超 | TaiwanStockInstitutionalInvestorsBuySell | 曾進入成交值前 200 名的股票 |
| 月營收 | TaiwanStockMonthRevenue | 曾進入成交值前 200 名的股票 |
| 美股（費半、台積電 ADR、那斯達克、標普 500、VIX） | USStockPrice | 2014-06 起 |

`data/market/*.csv` 是加權指數、0050、00631L、除權息與美股的小份資料（停止更新，到 2026-12-16）。

## 下載

需要 Python 3.11 以上與 FinMind token。

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env      # 用記事本打開 .env，填入 FINMIND_TOKEN
```

| 指令 | 用途 |
|---|---|
| `python -m twswing.data.download` | 下載完整資料庫到 `data/twswing.sqlite`（免費會員每小時 600 次，第一次約 6～7 小時；可以中斷，重跑會從斷點繼續） |
| `python -m twswing.data.download --stocks 2330,2317` | 只抓指定股票（測試用） |
| `python -m twswing.data.market` | 重抓 `data/market/` 的小份資料（約 12 次查詢） |
| `python -m twswing.data.market --build-db data\market.sqlite` | 用 `data/market/` 的 CSV 建小資料庫 |
| `python -m pytest` | 跑測試 |

## 在 GitHub 上下載（不用開電腦）

到 repo 的 **Actions → 下載資料 → Run workflow** 按下去。用的是 repo 的 secret `FINMIND_TOKEN`，沒有排程，只在你按的時候跑。

- 完整下載約 6～7 小時，GitHub 一次最多跑 6 小時：第一次跑完如果摘要寫「還沒抓完」，再按一次 Run workflow，會從斷點接著抓。
- 抓完時，那次執行頁面最下面的 **Artifacts** 有 `twswing-sqlite`（壓縮的資料庫），保留 90 天。下載後解壓縮到 `data\`。
- 想從頭重抓，按 Run workflow 時勾選「從頭重抓」。

FinMind 的資料依其服務條款不得轉散布，這個 repo 請保持私人。
