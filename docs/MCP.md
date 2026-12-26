# MCP 連接器：讓 Claude 查資料、跑每日更新、用講的記一筆

`mcp/` 是一個 Cloudflare Worker。加到 Claude 當自訂連接器後，Claude（包括每天的雲端排程）可以：

| 工具 | 做什麼 |
|---|---|
| `get_today` | 今天的燈號、建議投入、可以買的名單，也含你登記的持股代號和損益%（唯讀） |
| `get_todays_picks` | 網站照規則算的今日個股候選，最多 5 檔：代號、名稱、理由、收盤、停損價、資料日期（唯讀，不含持倉） |
| `get_data_freshness` | 資料更新到哪天（唯讀） |
| `list_holdings` | 持倉和該賣的提醒（唯讀） |
| `run_daily_update` | 按 GitHub Actions 的「每日更新」；今天的資料已經完整時不重跑（除非 `force`），同時只會有一個在跑 |
| `get_update_status` | 每日更新跑到哪裡（`wait_seconds` 最多 50 秒內等它跑完），跑完附上資料日期 |

登入：連接時會開一個頁面，輸入網站同一組密碼；同一個地方 15 分鐘內試太多次要等一下再試。連上後有在用就不會到期，放著 60 天沒用才要重新連接。
連接器自己存一份 `SITE_PASSWORD`：換網站密碼時這裡也要一起改（[SETUP.md](SETUP.md) 第 6 節），改了以後 Claude 要重新連接一次。換 `API_KEY` 也一樣要重新連接。
讀資料走 Render 後端（帶 API_KEY），和網站一樣。登入頁另外可以勾「用講的記帳」，沒勾就只有上面這幾個工具。
每日更新本身還是在 GitHub Actions 跑（公開 repo 免費、有本機資料快取），連接器只負責按下去和看結果。

## 今日候選（`get_todays_picks`）

給盤前信用。名單是每晚存的個股候選（現在只有「新高突破」，還在模擬實驗），不是買進建議。
只有 `status` 是 `ok` 時 `picks` 才有股票，其他情況一律是空的，舊名單不會被當成今天的：

| `status` | 意思 |
|---|---|
| `ok` | `picks` 是 `for_date` 那天的候選，用 `data_date` 的收盤算的 |
| `no_picks` | 資料是新的，但沒有股票符合規則 |
| `closed` | 今天台股休市 |
| `stale` | 網站資料過期（每日更新沒跑或失敗） |
| `incomplete` | 那天的資料沒收齊 |
| `unavailable` | 後端還在醒來或讀不到，等 30 秒再叫一次 |

`picks` 每檔有 `rank`、`code`、`name`、`reason`、`close`、`stop`、`warning`、`warning_status`。
`warning_status`：`listed`＝被列入注意股或處置股、`clear`＝查過沒有、`unknown`＝交易所名單沒收齊，不能當成沒有。
只用這個工具時不需要 `GITHUB_TOKEN`，那把只有 `run_daily_update` 和 `get_update_status` 會用。

## 用講的記一筆（登入時勾了才有）

登入頁有兩格可以勾：**持倉**、**現金和信貸**。勾了哪一格才有那一種；都沒勾，或這個功能上線以前就連上的，只能看。
要開或要關，都是在 Claude 把這個連接器中斷、再連一次，重新勾。

| 工具 | 做什麼 |
|---|---|
| `prepare_record` | 試算：原本多少、會變成多少，回一個 15 分鐘有效的確認碼。不寫 |
| `confirm_record` | 帶確認碼才真的寫。四個裡面只有這個會改資料 |
| `prepare_undo` | 試算復原，一樣要 `confirm_record` 才會復原 |
| `list_records` | 最近記過哪些（現金和信貸不列金額） |

能記的：買進、賣出、照券商改、領到配息、配股、登記本來就有的；銀行現金（改成多少、增減多少、拿掉）、信貸（還剩多少、利率、每月還多少、還到哪個月、拿掉）。
分割、轉入、停損價、風險線還是到網站上改。賣出的賺賠不會自己算進本金。

- **算法**：叫網站「記一筆」和資產頁同一套函式，不另外寫。試算是真的在資料庫裡做一遍再倒回，所以唸出來的就是會寫進去的。
- **防聽錯**：成交價不在當天範圍、日期沒開盤、位數差 10 倍、名字只有一部分像、跟最近記過的很像，都會說出來；分不出是哪一檔、哪一家就擋下。
- **不重複**：同一個確認碼只寫一次；同一天一模一樣的買賣再講一次會先問。準備好之後網站上的數字又變了，就不寫。
- **復原**：照寫之前的樣子放回去。之後又改過同一檔（同一家）的不能復原，要到網站上改。紀錄放 90 天。
- **通知**：每寫一次，推一則到開過通知的手機，只說改了持倉還是資產頁，不寫數字。
- **隱私**：紀錄存在資料庫 `voice_changes`，不進每天的備份。以前連接器完全讀不到現金和信貸；勾了「現金和信貸」之後，Claude 查得到每一家的名字和金額（準備一筆就會看到原本多少），改的時候金額會留在對話裡。不想這樣就不要勾那一格。

**擋得住和擋不住的**：確認碼保證「寫的就是網站算給 Claude 看的那一份」。但確認碼是 Claude 自己拿著的，網站沒辦法確認它真的唸給你聽、你真的說對，所以擋不住 Claude 被外來文字騙到、自己確認。
能擋這個的是：
1. 在 Claude 的連接器設定裡，`prepare_record`、`confirm_record`、`prepare_undo` 都不要設成一律允許。
2. 會自己跑的排程，提示裡寫明不要用這三個工具。
3. 真的被亂改時，手機會收到通知，紀錄裡看得到，也能復原。

這個功能只改網站上的帳，不會下單，也不會動到銀行或券商。

## 設定步驟

### 1. GitHub
1. 帳號付款有問題時 Actions 不會跑（12/21 起「recent account payments have failed」）：
   Settings → Billing and licensing，看哪一筆付款失敗，更新付款方式或結清。
2. 建一把 token：Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token。
   Repository access 選 Only select repositories → `tw-swing-lab`；Permissions 只開 **Actions: Read and write**。
   這把 token 只放進 Cloudflare 的密鑰 `GITHUB_TOKEN`，不要貼到別處。到期前要換一把。

### 2. Cloudflare
`wrangler.jsonc` 的 `MCP_RESOURCE` 要先換成 `https://tw-swing-lab-mcp.<你的 workers.dev 子網域>.workers.dev/mcp`。

**用電腦（裝好 Node）：**
```sh
cd mcp
npm install
npx wrangler login
npx wrangler secret put SITE_PASSWORD     # 網站密碼
npx wrangler secret put API_KEY           # 和 Cloudflare Pages 的 API_KEY 一樣
npx wrangler secret put GITHUB_TOKEN      # 上面 GitHub 的 token
npx wrangler deploy                       # KV 的 id 已寫在 wrangler.jsonc
```
（`secret put` 在 Worker 還不存在時會先建一個空的 Worker，沒關係。）

**只用瀏覽器：** Workers & Pages → Create → Import a repository → 選 `tw-swing-lab`，
根目錄填 `mcp`，部署指令 `npx wrangler deploy`。**先等第一次建置成功**（打開 Worker 網址會看到「tw-swing-lab MCP：連接網址是 /mcp」），
再到這個 Worker 的 Settings → Variables and Secrets，類型選 **Secret**，加 `SITE_PASSWORD`、`API_KEY`
（要用 `run_daily_update` 才再加 `GITHUB_TOKEN`），按 Deploy。
建置還沒完成就在網頁上改設定，可能會把範例的 Hello World 蓋回正式版；遇到時到 Deployments／Builds 重跑最新一次建置。

KV（`OAUTH_KV`）用 `wrangler.jsonc` 裡的 id。換 Cloudflare 帳號時把 id 拿掉，第一次部署會自動建一個，
再把新的 id 填回去；不填的話下一次部署會因為同名的 KV 已經存在而失敗。

### 3. Claude
claude.ai → Customize → Connectors → Add custom connector，網址填 `MCP_RESOURCE` 那個網址，
按連接、輸入網站密碼；要用講的記帳就勾那兩格。雲端排程要能自己跑，`run_daily_update` 和 `get_update_status` 的權限設成允許。

## 本機測試
`npx wrangler dev` 後用 MCP Inspector 連 `http://localhost:8787/mcp`；`.dev.vars` 放 `SITE_PASSWORD`、`API_KEY`、`GITHUB_TOKEN`（不進 git）。
`npm install` 後可以跑測試：`node --test test/*.mjs`（連接器在本機跑，GitHub 和後端都是假的）。
