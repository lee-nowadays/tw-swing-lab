# MCP 連接器：讓 Claude 查資料、跑每日更新、語音記帳

`mcp/` 是一個 Cloudflare Worker。加到 Claude 當自訂連接器後，Claude（包括每天的雲端排程）可以：

| 工具 | 做什麼 |
|---|---|
| `get_today` | 今天的燈號、建議持股比例、候選股，也含你的持股代號和報酬率（唯讀） |
| `get_todays_picks` | 網站依策略條件選出的今日候選股，最多 5 檔：代號、名稱、理由、收盤、停損價、資料日期（唯讀，不含持股） |
| `get_data_freshness` | 資料更新到哪天（唯讀） |
| `list_holdings` | 持股和賣出提醒（唯讀） |
| `get_stock` | 一檔台股、美股或 ETF 的近況：收盤、漲跌、均線乖離率、法人和月營收或本益比（唯讀） |
| `get_us_market` | 美股大盤：指數、幾成股票在均線上、類股、漲跌幅排行（唯讀） |
| `get_paper_accounts` | 模擬帳戶各自的損益和報酬率；隔日沖三版的績效和最近 5 天各選了什麼、為什麼（唯讀） |
| `get_sold` | 已實現損益，沒說期間就是今年（唯讀，登入時勾了「持股」才有） |
| `get_net_worth` | 淨資產走勢：和一週、一個月、三個月前比（唯讀，勾了「現金和信貸」才有） |
| `run_daily_update` | 按 GitHub Actions 的「每日更新」；今天的資料已經完整時不重跑（除非 `force`），同時只會有一個在跑 |
| `get_update_status` | 每日更新跑到哪裡（`wait_seconds` 最多 50 秒內等它跑完），跑完附上資料日期 |

登入：連接時會開一個頁面，輸入網站同一組密碼；同一個地方 15 分鐘內試太多次要等一下再試。連上後有在用就不會到期，放著 60 天沒用才要重新連接。
連接器自己存一份 `SITE_PASSWORD`：換網站密碼時這裡也要一起改（[SETUP.md](SETUP.md) 第 6 節），改了以後 Claude 要重新連接一次。換 `API_KEY` 也一樣要重新連接。
讀資料走 Render 後端（帶 API_KEY），和網站一樣。登入頁另外可以勾「語音記帳權限」，沒勾就沒有寫著要勾的那兩個，也不能記。
每日更新本身還是在 GitHub Actions 跑（公開 repo 免費、有本機資料快取），連接器只負責按下去和看結果。

## 三組可以分開開

`mcp/src/record.js` 最上面的 `GROUPS`：`look`（上面五個 `get_…` 查數字）、`watch`（停損價、自選股）、`split`（股票分割、從其他券商匯入）。
從那一行拿掉一個、推上 `main`，那一組的工具、能記的種類、登入頁上的字就整組不見，其他照舊；後端不用改。
查數字的算法在 `src/twswing/web/look.py`（`/api/look/…`），叫的是網站那幾頁同一套函式，只挑幾個數字、換成看得懂的名字。
工具有增減之後，Claude 那邊可能還記著舊的清單：重新連接一次；還是沒有，就把連接器移除再加一次。

## 今日候選（`get_todays_picks`）

給盤前信用。名單是每晚存的候選股（現在只有「突破新高」，還在模擬實驗；每檔的原因是紀錄裡存的字，寫「新高突破」），不是買進建議。
只有 `status` 是 `ok` 時 `picks` 才有股票，其他情況一律是空的，舊名單不會被當成今天的：

| `status` | 意思 |
|---|---|
| `ok` | `picks` 是 `for_date` 那天的候選股，用 `data_date` 的收盤算的 |
| `no_picks` | 資料是新的，但沒有股票符合條件 |
| `closed` | 今天台股休市 |
| `stale` | 網站資料過期（每日更新沒跑或失敗） |
| `incomplete` | 那天的資料沒收齊 |
| `unavailable` | 後端還在醒來或讀不到，等 30 秒再叫一次 |

`picks` 每檔有 `rank`、`code`、`name`、`reason`、`close`、`stop`、`warning`、`warning_status`。
`warning_status`：`listed`＝被列入注意股或處置股、`clear`＝查過沒有、`unknown`＝交易所名單沒收齊，不能當成沒有。
只用這個工具時不需要 `GITHUB_TOKEN`，那把只有 `run_daily_update` 和 `get_update_status` 會用。

## 語音記帳（登入時勾了才有）

登入頁有兩格可以勾：**持股**、**現金和信貸**。勾了哪一格才有那一種；都沒勾，或這個功能上線以前就連上的，只能看。
要開或要關，都是在 Claude 把這個連接器中斷、再連一次，重新勾。

| 工具 | 做什麼 |
|---|---|
| `prepare_record` | 試算：原本多少、會變成多少，放到網站上等你按。不寫 |
| `prepare_undo` | 試算復原，一樣等你按 |
| `list_records` | 剛剛那份儲存了沒、最近記過哪些（現金和信貸不列金額） |

**儲存只有一個地方：你自己在網站上按「確認」**（復原的是按「復原」，不要就按「取消」；每一頁最上面會跳出那一份，`VoiceWaiting.vue`）。這幾個按鈕名在網站、連接器（`mcp/src/record.js`、`index.js`）和推播（`voice.py`）要一樣，改了要一起上線。連接器沒有「確認」這個工具，Claude 自己寫不了。
開過通知的手機會收到一則，點了就打開網站。一次只有一份在等：重講一次就換成新的，前一份作廢；15 分鐘沒按也作廢；連按幾次只寫一次。

**網站上也可以直接講**（12/28）：持股、資產頁上面有輸入框（`SayBox.vue`），按手機鍵盤的麥克風講、或打字。`POST /api/voice/say` 用 `hear.py` 的固定規則聽懂，不用 AI、不花錢，之後的試算、「確認」、復原是同一套。
聽懂的條件是整句每個數字都有地方放、而且只有一種說得通；不然就說哪裡不懂，不猜。那句話本身不存，只給網站用，連接器沒有接。
不用網頁自己收音：iPhone 主畫面的 App 用 `webkitSpeechRecognition` 常常第二次就沒反應（WebKit bug 321436、225298），鍵盤的麥克風是系統的。

能記的：買進、賣出、調整股數和均價、現金股利、股票股利、新增原有持股；銀行現金（改成多少、增減多少、刪除）、信貸（貸款餘額、利率、月付金、到期日、刪除）；薪資收入和每月支出（12/29，只有連接器能記，網站的輸入框還聽不懂，資產頁上可以直接填）；停損價（設定、刪除）、自選股（加入、移除）；股票分割、從其他券商匯入。畫面和回話教人講的字，照著唸都要聽得懂（`tests/test_hear.py`）。
風險檢查的標準、新的自選股群組、反分割和減資還是到網站上改（反分割、減資也可以用「調整股數、均價」）。賣出的損益不會自己算進本金。

- **算法**：叫網站「新增交易」和資產頁同一套函式，不另外寫。試算是真的在資料庫裡做一遍再倒回，所以網站上看到的就是會寫進去的，不是 Claude 轉述的。
- **防聽錯**：成交價不在當天範圍、日期沒開盤、位數差 10 倍、改成 0 或從 0 改上去、名字只有一部分像、跟最近記過的很像，都會說出來；分不出是哪一檔、哪一家就擋下。
- **口語的叫法**：「五零」「五十」當 0050，「正二」先看你手上的正二，沒有就當 00631L；對到哪一檔會說出來。美股零碎股（不到一股）記不進去。
- **買賣沒講現金**：回給 Claude 銀行名字和大概的錢，叫它順便問要從哪一家扣、進哪一家；配息也問。買賣和現金一起講的，資產頁就不再問；沒一起講的，資產頁問到你改好為止，補講時說是那筆買賣的錢（`paid`）才停。調整股數也一樣；股票股利、只改均價沒有錢進出，不問；事後在網站上改明細，用講的管不到。
- **分割**：可以說一股變幾股，或分割後一共幾股。只乘分割那天之前就有的；那天和之後買的、匯入的是新股數，照加（和網站的提醒 `splits.py` 同一個算法）。說「一共幾股」是分割那天收盤時的，那天買的也算在裡面。不到一股的不算進去、會說出來。沒說日期就用網站看到的那一次，網站沒看到才問。停損價不會跟著變，會提醒。
  那天或之後調整過股數均價、記過分割、記過賣出的擋下來，會說要怎麼記：還沒新增分割就先記的賣出，損益是用分割前的均價算的，要先刪除、新增分割再記。
- **從其他券商匯入**：沒說均價也收，那一檔的均價和損益會先算不出來，之後用「調整股數、均價」補。股票分割、匯入沒有錢進出，不問現金。「甲銀行匯入五千」說的是存錢，後面是股票和股數的才當成匯入股票。
- **停損價**：只是提醒，不會自動賣；不低於最新收盤價、或不到一半，會先說。備註、均價不會動到。
- **自選股**：只有一組就放那組，好幾組要說是哪一組；加在最後面，復原時放回原本的位置。
- **還沒扣款**：台股買賣完兩個交易日後銀行才扣款、入帳。買賣和現金一起講的用增減，先記進去；這兩天把現金「改成」銀行的餘額，會提醒那筆可能還沒扣。
- **不重複**：同一份只寫一次；同一天一模一樣的買賣再講一次會先問。準備好之後網站上的數字又變了，就不寫。
- **復原**：照寫之前的樣子放回去。之後又改過同一檔（同一家）的不能復原，要到網站上改。紀錄放 90 天。
- **通知**：每準備好一份，推一則到開過通知的手機，只說要改持股還是資產頁，不寫哪一檔和數字。
- **隱私**：紀錄存在資料庫 `voice_changes`，不進每天的備份。以前連接器完全讀不到現金和信貸；勾了「現金和信貸」之後，Claude 查得到每一家的名字和金額（準備一筆就會看到原本多少），改的時候金額會留在對話裡。不想這樣就不要勾那一格。
- **刪掉的銀行**：在網站或用講的刪除一家銀行後，用講的改過它的那幾筆紀錄（含當時的金額）還會在 `voice_changes` 放最多 90 天，復原要用；過期之後，下次打開網站時刪掉。
- **重新連接**：同一種 Claude（同一個 client）連過的舊連線會斷，那幾台要各自再連一次。每天的排程用的是同一個連接器的話，跟著新的走。

**擋得住和擋不住的**：Claude 被網頁、新聞裡的字騙到時，最多只能多準備一份，你不按就不會寫。擋不住的是：
1. 你沒看清楚就按。卡片上的字是網站自己算的，看卡片，不要只聽 Claude 說。
2. 你讓 Claude 操作登入著這個網站的瀏覽器：那時它按得到。
3. 被騙的 Claude 看得到你開放的內容（持股，勾了的話還有現金和信貸）。會自己跑的排程，提示裡還是寫明不要用 `prepare_record`、`prepare_undo`，免得手機亂響。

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
根目錄填 `mcp`，部署指令 `npx wrangler deploy`。**先等第一次建置成功**（打開 Worker 網址會看到「tw-swing-lab MCP：連接網址為 /mcp」），
再到這個 Worker 的 Settings → Variables and Secrets，類型選 **Secret**，加 `SITE_PASSWORD`、`API_KEY`
（要用 `run_daily_update` 才再加 `GITHUB_TOKEN`），按 Deploy。
建置還沒完成就在網頁上改設定，可能會把範例的 Hello World 蓋回正式版；遇到時到 Deployments／Builds 重跑最新一次建置。

KV（`OAUTH_KV`）用 `wrangler.jsonc` 裡的 id。換 Cloudflare 帳號時把 id 拿掉，第一次部署會自動建一個，
再把新的 id 填回去；不填的話下一次部署會因為同名的 KV 已經存在而失敗。

### 3. Claude
claude.ai → Customize → Connectors → Add custom connector，網址填 `MCP_RESOURCE` 那個網址，
按連接、輸入網站密碼；要語音記帳就勾那兩格。雲端排程要能自己跑，`run_daily_update` 和 `get_update_status` 的權限設成允許。

## 本機測試
`npx wrangler dev` 後用 MCP Inspector 連 `http://localhost:8787/mcp`；`.dev.vars` 放 `SITE_PASSWORD`、`API_KEY`、`GITHUB_TOKEN`（不進 git）。
`npm install` 後可以跑測試：`node --test test/*.mjs`（連接器在本機跑，GitHub 和後端都是假的）。
