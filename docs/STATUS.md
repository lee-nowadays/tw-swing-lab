# 專案現況（交接用）

> 給接手的 Claude 或開發者看。使用說明在 [README](../README.md)，規則細節與所有研究紀錄在 [SPEC.md](SPEC.md)。最後更新：2026-10-19（晚上）。

## 與使用者協作的約定

- **一律用繁體中文回覆**。使用者用 Windows，主要在手機上看 Discord。
- 需要使用者決定時，用編號問題（Q1、Q2…）附上建議答案；使用者通常回「yes」或只改個別題號。
- **不要傳 HTML 報告**（使用者不會打開）。重點直接寫在回覆裡，研究結論推到 Discord 研究頻道。
- **Discord 卡片的寫法**（使用者 2026-10-18 要求）：
  - 一律用中文名稱、不用代號；只說明策略是什麼、成效如何、該做什麼，不寫過往決策或「哪些沒通過」。
  - 數字用等寬的程式碼區塊對齊，中文名稱放在最後一欄（`twswing.discord.code_table`）；報酬和「最慘時跌多少」分開，取整數或一位小數；不用「報酬÷回撤」「樣本內」「RSI」等術語。
  - 研究卡片：標題就是結論，說明最多兩行，一張卡 3～4 個欄位。格式見 `src/twswing/research.py`，範例 `research/2026-10-18-strategies.json`。
- 程式與技術文件內部仍用代號，對照如下（`src/twswing/paper/d3.py` 的 `DISPLAY_NAMES`）：

| 代號 | 中文名稱 | 規則 |
|---|---|---|
| D3 | 正二分批 | 加權指數收盤 > 40MA 買 1 份（總資產 ÷ 3）；新一次超賣（RSI(2) 由 ≥ 10 跌破 10）加碼 1 份，最多 3 份；收盤 < 40MA 全賣；平均成本 −30% 停損 |
| D6 | 正二滿倉 | 加權指數收盤 > 40MA 全部資金買 00631L；收盤 < 40MA 全賣；平均成本 −30% 停損 |
| D10 | 正二交叉 | 加權指數 20 日均線 > 60 日均線（月線在季線之上）全部資金買 00631L；20MA < 60MA 全賣；平均成本 −30% 停損。2026-10-19 加入的觀察帳戶，回測先看過才挑的（SPEC「均線交叉 D10」） |
| P1 | 0050＋正二各半 | 一半 0050 買進持有、一半跑 D6，不再平衡（以 D6 與同期 0050 各一半計算，不另開帳戶） |
| E2 | 0050 定期定額 | 每月第一個交易日開盤買一期；模擬帳戶 50 萬分 3 期（2026-11-02、12-01、2027-01-04） |

## 目前階段

**前瞻模擬觀察期：2026-10-16 起，到 2027-01 中**，各帳戶 50 萬。以「行為與回測一致」為標準，期間不調整規則、**不研究新的個股策略**（個股方向已結案，見 SPEC 決策紀錄 2026-10-18）。

回測成效（2015-04-09～2026-10-16，已扣成本）：

| | 年化 | 最大回撤 |
|---|---|---|
| 正二滿倉 | 26.8% | −32.5% |
| 0050＋正二各半 | 24.3% | −29.8% |
| 正二分批 | 16.3% | −19.4% |
| 0050 買進持有 | 21.0% | −34.0% |
| 正二交叉（到 10/19，觀察用） | 31.0% | −37.2% |

美股與台指期夜盤只當參考資訊，放在盤前卡片。

## 系統

| 項目 | 位置／說明 |
|---|---|
| 收盤卡片 | `python -m twswing.paper.d3 [--notify] [--force]`：一次跑 D3、D6、D10、E2（P1 由 D6 與 0050 算出）；狀態檔已是今天就略過（`--force` 除外）。`.github/workflows/daily-signal.yml`，週一至週五台灣 18:30（備援 19:20），結果寫回 `paper/` |
| 狀態檔 | `paper/d3_state.json`（D6 在 `d6`、D10 在 `d10`、E2 在 `e2`），每日資產 `paper/d3_history.csv`、`paper/d6_history.csv`、`paper/d10_history.csv` |
| 盤前卡片 | `python -m twswing.paper.premarket [--notify] [--force]`；`.github/workflows/premarket.yml`，週一至週五 07:45（備援 08:05）。讀狀態檔列出今天的動作，加上台指期夜盤（FinMind `TaiwanFuturesDaily`）與美股；資料未更新時每 5 分鐘重查到 08:20 |
| 週報 | 收盤工作在本週最後一個交易日加發。正常範圍表 `paper/d3_expectations.csv`、`paper/d6_expectations.csv`、`paper/d10_expectations.csv`（`python -m twswing.paper.expectations [--strategy D6] [--db data/market.sqlite]`，小資料庫即可） |
| 回測資料 | `data/market/*.csv`（加權指數、0050、00631L、除權息與分割、5 項美股），`python -m twswing.data.market` 每次整段重抓（約 12 次查詢），新資料比舊的少時不覆蓋。`.github/workflows/market-data.yml` 週一至週五 19:05（備援 19:50）更新並 commit；`--build-db` 轉成回測用 SQLite，和完整資料庫的結果相同 |
| 每月回測 | `python -m twswing.paper.monthly`：資料最新一天是今天、且是月初第一個交易日時，結算到上個月底，推到研究頻道（`--force` 測試用） |
| 每日複盤 | 18:30 收盤卡片的「🔍 今日複盤」：加權與 00631L 漲跌、核對昨天計畫的買賣今天有沒有照做（讀上一份狀態檔）、各帳戶今日損益、是否在正常範圍內 |
| 每週複盤 | 每週五 19:40 由排程（trigger `trig_01LAXi7VeAZy3gvhKxUew1tj`，`CRON_TZ=Asia/Taipei 40 19 * * 5`）喚醒專門的複盤對話（session `session_017pHZGP9yGyEo369JacdL2y`，Sonnet 5.5，連著這個 repo），照 `docs/REVIEW.md` 檢查一週，寫 `research/<日期>-weekly-review.json` 推到研究頻道。會用到使用者的 Claude 額度 |
| 研究結論 | `research/<日期>-<主題>.json` 推上 main 後，`.github/workflows/research.yml` 自動推到研究頻道（只送新增的檔案；手動觸發可重送） |
| Discord | 投資頻道 `DISCORD_INVESTOR_WEBHOOK_URL`、研究頻道 `DISCORD_RESEARCH_WEBHOOK_URL`；共用程式在 `src/twswing/discord.py`，送出前檢查長度限制 |
| 外部排程 | cron-job.org 在 07:45、18:30、19:05、19:20 呼叫 GitHub API 的 `workflow_dispatch`，帶 `scheduled=true`（當成排程：檢查今天是否已執行過、不加 `--force`）。設定步驟 [SCHEDULER.md](SCHEDULER.md)，token 由使用者建立、只放在 cron-job.org |
| 備援排程 | GitHub 的排程可能延遲很久（2026-10-19 07:45 的盤前卡片 09:40 才執行）。三個排程 workflow 各有第二個時間；`.github/scripts/already_ran_today.py` 用 `gh run list` 查今天（台灣時間）是否已有成功的排程執行，有就略過後面的步驟，所以備援那次也會顯示成功。盤前卡片加 `--manual`：手動補送過也算。收盤卡片若狀態檔已是今天就略過（手動 `--force` 除外）。盤前卡片 09:00 後才送出時，最上面註明「排程延遲」，13:30 後不送。FinMind 美股資料每天 08:00 更新，所以盤前排程無法再提早 |
| 失敗通知 | 四個 workflow 失敗時，`.github/scripts/notify_failure.py`（只用標準函式庫）推一張 ⚠️ 卡片到對應頻道；程式自己已推送警告時會留下 `$RUNNER_TEMP/discord-notified`，避免重複通知 |
| 回測 | `python -m twswing.backtest.run --strategies <代號>`，一份報告最多 3 個策略；2022 年以後的結果加 `--out-of-sample --confirm-frozen` |
| 完整資料庫 | `data/twswing.sqlite`（不進 git，約 420 MB，資料至 2026-10-16，含個股日K、三大法人、除權息、美股、月營收；壓縮檔已直接傳給使用者）。只有個股研究需要；增量更新一次約 4,100 次查詢、7 小時，使用者選擇不排程（2026-10-18） |
| 測試 | `python -m pytest`（121 個） |

## 研究原則

- 新策略先把規則與門檻寫進 SPEC 並 commit，再跑回測。以 2015–2021 判斷是否通過，2022 年以後的結果只當參考（那段資料已在 D3 驗收時用過），通過後還要經過前瞻模擬。
- 只描述、不拿來選規則的分析（正常範圍、3 個月表現）用到最新資料。

## 環境限制（雲端 session）

- GitHub：可推送程式與 workflow、可手動觸發 workflow；**不能**建立 Release、不能設定 Actions secrets、讀不到 Actions 的 log（`gh run list` 看得到每次執行的結果），也看不到 Discord。secrets（`FINMIND_TOKEN`、`DISCORD_INVESTOR_WEBHOOK_URL`、`DISCORD_RESEARCH_WEBHOOK_URL`）由使用者設定。
- 網路白名單：`api.finmindtrade.com`、`finmind.github.io`、`openapi.twse.com.tw`、`www.tpex.org.tw`。證交所 OpenAPI 會擋雲端 IP。
- FinMind 免費註冊會員每小時 600 次，偶有暫時性 402；新聞、處置股、產業鏈需付費或無法批次查詢。
- 背景工作最長 2 小時；容器閒置時可能重啟，未受追蹤的程序會消失（檔案會保留）。
- 手續費：使用者在統一證券，成交時收全額、隔月折讓（目前有優惠，實際 0 元），優惠到期後折數未知。模擬用 6 折；用全額重跑過，結論不變。

## 日後規劃

| 時間 | 事項 | 要確認什麼 |
|---|---|---|
| 2026-10-19（一）07:45 | 第一次自動推送盤前卡片 | **排程延遲約 2 小時**，09:40 才執行（09:19 已手動補送，所以使用者收到兩張），之後加了備援時間與延遲註記。若之後常常開盤後才送出，改用外部排程（例如 cron-job.org）呼叫 `workflow_dispatch`，需要使用者建立 GitHub token |
| 2026-10-19（一）18:30 | 第一筆模擬成交（正二分批買第 1 份、正二滿倉全部買進） | 成交價為 10/19 開盤價（含 0.1% 滑價），金額、股數合理。**18:30、19:20 的排程到 19:48 都沒觸發，19:49 手動補送成功**；兩個帳戶都以開盤價 36.08 × 1.001 成交，正確。當天加權收在 40 日均線下 0.7%，隔天全部賣出；收盤卡片加上「今天已產生過就略過」，延遲的排程晚到也不會重送 |
| 2026-10-20（二） | 外部排程第一次觸發（使用者設定 cron-job.org 後）；正二分批、正二滿倉全部賣出，正二交叉續抱 | `gh run list` 有 07:45、18:30 左右的 `workflow_dispatch` 執行；兩個賣出的成交價為開盤價 × 0.999 |
| 每週最後一個交易日 | 週報 | 各策略是否在正常範圍內 |
| 2026-11-02、12-01、2027-01-04 | 0050 定期定額三期 | 前一天的收盤卡片有列出，模擬帳戶有買進 |
| 2026-12 下旬 | FinMind 2027 年交易日曆 | 目前只到 2026 年底；12/31 的月初提醒與週報靠它判斷下一個交易日 |
| **2027-01 中** | **觀察期結束檢討** | 系統是否可靠；要不要小額真錢跟單、跟哪個策略；長期資金是否以 0050 定期定額為主 |

真錢跟單前要先做：

- **記錄實際成交價**：使用者填入實際成交價與股數，和模擬的開盤價比對，量出真實滑價。
- **確認手續費折扣**：優惠到期後的折數，必要時調整 `src/twswing/config.py` 的 `commission_discount`。
