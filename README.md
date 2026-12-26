# tw-swing-lab

每天看「規則現在怎麼說、我的錢怎麼樣」的個人網站，加上背後的台股資料庫和回測。網站只寫規則的狀態，不對真錢出買賣建議。

- **今天**：大盤偏強／普通／轉弱、ETF 換檔規則和 QQQ 200 日線規則現在的狀態；照規則每天算的個股候選（只列出來，不給股數，處置股、注意股會標出來）；這筆錢照規則會買成什麼（換算成張和零股）。燈號或規則有變的那天可以推播到手機。
- **持倉**：自己輸入手上的股票（明細、調整成本、停損價）；每天加密備份一份。
- **資產**：台股、美股、各家銀行的現金和信貸放在一起，算淨資產、實際曝險、大跌大約少多少，和照策略訂的風險線比（曝險上限跟著 ETF 換檔規則變，可以自己改）。金額只存在網站的資料庫，不進 repo，也不進每天的備份。打開網站的那天會記一筆總數，畫成淨資產的變化。
- **模擬帳戶**：照規則每天自己下單的假帳戶，可以選開始日和本金。
- **其他**：選股、個股頁、市場儀表板、ETF 成分透視、前瞻檢查。

上線步驟見 [docs/SETUP.md](docs/SETUP.md)（Neon 資料庫、Render 後端、Cloudflare Pages 網頁＋密碼，全部免費方案）。

## 怎麼判斷

| 部分 | 規則 | 程式 |
|---|---|---|
| 大盤強弱 | 加權趨勢（200／50 日線）、普通股站上 200 日線的比例與其動能、成交值 5,000 萬以上個股多頭排列的比例，合成 0～100 分 | `analysis/regime.py` |
| ETF 換檔規則 | 在 2015–2021 年找報酬最高的規則，2022 年後驗證；目前是「加權站上 200 日線（上下 2% 緩衝）拿 00631L，跌破換 0050」 | `analysis/etf.py` |
| 個股型態 | 現在只算新高突破（模擬實驗，2026-12-18 登記、12 個月期限，到 2027-12-17）；VCP、上升趨勢拉回、相對強勢動能、月營收新高、法人連續買超第三輪移除（程式留著；法人 12/23 用同參數重驗過，還是沒過）。只看日均成交值 5,000 萬以上 | `analysis/patterns.py`、`status.py` |

回測與參數：`python -m twswing.research.backtest --db data/twswing.sqlite`，結果在 `results/backtest.json`，選好的參數在 `config/strategy.json`（GitHub Actions「回測」會在手動下載完整資料後自動跑；main 上只算不存，網站的回測數字先凍結，要換見 [docs/revalidate-2027-01.md](docs/revalidate-2027-01.md)）。

舊的策略模擬交易系統已在 2026-12-17 停止，規則與結果記錄在 [archive/STRATEGY_RECORD.md](archive/STRATEGY_RECORD.md)。

## 程式結構

| 位置 | 內容 |
|---|---|
| `src/twswing/data/` | FinMind 下載完整資料庫（SQLite） |
| `src/twswing/analysis/` | 燈號、ETF 規則、個股型態 |
| `src/twswing/sim/` | 模擬交易引擎、模擬組合 |
| `src/twswing/research/` | 回測與找參數 |
| `src/twswing/web/` | 每日更新（交易所公開資料，抓不到才用 FinMind）、Postgres 資料表、FastAPI |
| `frontend/` | Vue 網頁與 Cloudflare Pages 轉送 |
| `.github/workflows/` | 每日更新（含保險補跑）、美股更新、每週補完整資料庫、回測、備份你輸入的資料、後端保持醒著 |

本機開發：`pip install -e ".[dev]"`、`python -m pytest`；後端 `DATABASE_URL=sqlite:///data/web.sqlite uvicorn twswing.web.api:app --reload`，網頁 `cd frontend && npm install && npm run dev`。

## 有哪些資料

| 資料 | 來源（FinMind 資料集） | 範圍 |
|---|---|---|
| 股票清單、下市櫃名單、交易日曆 | TaiwanStockInfo、TaiwanStockDelisting、TaiwanStockTradingDate | 全部 |
| 日K（含加權指數 TAIEX、0050、00631L） | TaiwanStockPrice | 2015 年後曾上市櫃的普通股（含已下市） |
| 除權息、減資、分割與面額變更 | TaiwanStockDividendResult 等 | 曾進入成交值前 200 名的股票 |
| 三大法人買賣超 | TaiwanStockInstitutionalInvestorsBuySell | 曾進入成交值前 200 名的股票 |
| 月營收 | TaiwanStockMonthRevenue | 曾進入成交值前 200 名的股票 |
| 美股（費半、台積電 ADR、那斯達克、標普 500、VIX） | USStockPrice | 2014-06 起 |

`data/market/*.csv.enc` 是加權指數、0050、00631L、除權息與美股的小份資料（加密存放，GitHub 上用 `scripts/market_data.sh open` 解開；停止更新，到 2026-12-16）。第 3～6 輪的事前登記研究封存在 `archive/research-2026-12/`。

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
| `python -m twswing.data.download --check` | 不下載，只看資料庫有沒有整套抓完 |
| `python -m pytest` | 跑測試 |

## 在 GitHub 上下載（不用開電腦）

到 repo 的 **Actions → 下載資料 → Run workflow** 按下去。平常不用按：每週日 02:00 和 09:00（台灣時間）會自動補抓，第一次通常抓不完，第二次接著抓完、上傳；第二次也沒抓完才會變紅。

- repo 是公開的，Artifacts 任何人都能下載，而 FinMind 的資料不得轉散布，所以資料庫一律加密：先在 **Settings → Secrets and variables → Actions** 加一個 secret `DB_ZIP_PASSWORD`（自己設的密碼），沒有它就不會產生下載檔。
- 什麼都不勾：把已存好的資料庫加密壓縮，幾分鐘就好；還沒整套抓完的不會壓縮，會請你改勾「補抓新資料」。那次執行頁面最下面的 **Artifacts** 有 `twswing-sqlite-encrypted`，保留 90 天；用 7-Zip 輸入同一個密碼解壓縮到 `data\`。
- 勾「補抓新資料」：先用 `FINMIND_TOKEN` 補抓到最新再壓縮，有新的交易日就要六七個小時；GitHub 一次最多跑 6 小時，摘要寫「還沒抓完」時再按一次（同樣勾補抓），會從斷點接著抓。
- 勾「從頭重抓」：不接上次的進度，約 6～7 小時，要按兩次。

FinMind 的資料依其服務條款不得轉散布：repo 是公開的，資料庫不要直接放進 repo，下載檔一律加密。
