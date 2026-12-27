# 上線設定清單

照順序做，全部用免費方案，大約 30～40 分鐘。做完每天打開網站就能看到大盤和規則現在的狀態。

整體長這樣：

- **GitHub Actions**：每天收盤後（台灣時間 18:30）抓資料、算燈號和買點，寫進資料庫。
- **Neon**：放網站要用的資料（近兩年行情和每天算好的結果，約 250 MB）。每天的更新在 GitHub 快取留一份近兩年的資料，只從 Neon 拿新的一天，免費方案每月 5 GB 的傳輸量用不完。完整的 2015 年起資料還是留在 `data/twswing.sqlite`，只給回測用。
- **Render**：後端 API（Python）。免費版 15 分鐘沒人用會睡著，第一次打開要等 30～60 秒。
- **Cloudflare Pages**：網頁（Vue），要輸入你設的密碼才進得去。

需要準備三個值，下面會一一拿到：

| 名稱 | 是什麼 | 放哪裡 |
|---|---|---|
| `DATABASE_URL` | Neon 資料庫連線字串 | GitHub secret、Render |
| `API_KEY` | 你自己編的一串亂碼，網頁和後端之間的密碼 | Render、Cloudflare Pages |
| `API_ORIGIN` | Render 給的後端網址 | Cloudflare Pages |

---

## 1. Neon：建資料庫

1. 到 <https://neon.tech> 用 GitHub 或 Google 帳號註冊（免費方案）。
2. 建一個 Project：名字 `tw-swing-lab`，Postgres 版本用預設，Region 選 **AWS Asia Pacific (Singapore)**。
3. 建好後在 Dashboard 按 **Connect**，複製連線字串（`postgresql://...` 開頭、結尾有 `?sslmode=require`）。這就是 `DATABASE_URL`，先貼在記事本。

## 2. GitHub：放連線字串、建資料庫

1. 打開 repo → **Settings → Secrets and variables → Actions → New repository secret**。
   名稱 `DATABASE_URL`，值貼上一步的連線字串。（`FINMIND_TOKEN` 原本就有，不用動。）
2. 到 **Actions → 每日更新 → Run workflow**，勾「第一次建資料庫」，按 Run。
   它會拿「下載資料」抓好的完整資料庫，把近兩年搬進 Neon，再算出最新一天的燈號。約 10～20 分鐘。
3. 跑完是綠勾就好。紅叉的話點進去看摘要，通常是 `DATABASE_URL` 貼錯。

## 3. 編一個 API_KEY

在 PowerShell 跑這行，會印出一串亂碼，這就是 `API_KEY`，也先貼在記事本：

```powershell
-join ((48..57) + (65..90) + (97..122) | Get-Random -Count 40 | ForEach-Object {[char]$_})
```

## 4. Render：架後端

1. 到 <https://render.com> 用 GitHub 帳號註冊，授權它讀 `tw-swing-lab` 這個 repo。
2. 按 **New → Blueprint**，選 `tw-swing-lab`。它會讀 repo 裡的 `render.yaml`，建一個叫 `tw-swing-lab-api` 的 Web Service（Free、新加坡）。
3. 它會問兩個值：`DATABASE_URL` 貼 Neon 的連線字串，`API_KEY` 貼第 3 步的亂碼。按 **Apply**。
4. 等幾分鐘部署完，上方會有網址，像 `https://tw-swing-lab-api.onrender.com`。這就是 `API_ORIGIN`。
5. 檢查：瀏覽器打開 `API_ORIGIN` 後面加 `/api/health`，看到 `{"ok":true}` 就對了。
   再打開 `/api/today`，應該看到 `{"detail":"需要 API key"}`，代表外人進不來。

## 5. Cloudflare Pages：架網頁

1. 到 <https://dash.cloudflare.com> 註冊（免費）。
2. 左邊 **Workers & Pages → Create → Pages → Connect to Git**，授權 GitHub、選 `tw-swing-lab`。
3. 建置設定：
   - Production branch：`main`
   - Framework preset：`Vue`（或 None）
   - Build command：`npm run build`
   - Build output directory：`dist`
   - Root directory（Advanced 裡）：`frontend`
4. **Environment variables** 加兩個（`API_KEY` 選 Encrypt）：
   - `API_ORIGIN` = Render 的網址（第 4 步）
   - `API_KEY` = 第 3 步的亂碼
5. 按 **Save and Deploy**。完成後會給你網址，像 `https://tw-swing-lab.pages.dev`。

## 6. 網站密碼：只讓你自己進得去

1. 自己想一個密碼（建議 12 個字以上），不用告訴任何人，也不要寫進 repo。
2. Cloudflare Pages 專案 → **Settings → Variables and Secrets → Add**：
   名稱 `SITE_PASSWORD`，值填你的密碼，類型選 **Secret**（Encrypt），Production 和 Preview 都加。
3. 到 **Deployments**，最新一筆右邊「⋯」→ **Retry deployment**（環境變數要重新部署才生效）。
4. 打開 Pages 網址會先看到密碼頁，輸入後 90 天內不用再輸入。

**換密碼**：有用 Claude 連接器的話，`SITE_PASSWORD` 有兩份，兩邊都要改成一樣的：

- 網站：Cloudflare Pages 專案的 `SITE_PASSWORD`，改完重新部署，所有裝置都會被登出。
- 連接器：Worker `tw-swing-lab-mcp` 的 `SITE_PASSWORD`（同樣在 Settings → Variables and Secrets，改完按 Deploy）。以前連上的會斷，回 Claude 重新連接、輸入新密碼。

沒設 `SITE_PASSWORD` 時網站只會顯示「還沒設定密碼」，不會把資料露出去。Render 那邊沒設 `API_KEY` 也會整個擋掉。

## 7. 每天自動更新（已經開著，不用設定）

排程都寫在 `.github/workflows/` 裡，合併到 main 就會照跑，時間都是台灣時間的平日：

- 18:30「每日更新」；19:30、21:30 是備援，已經完整跑過就直接結束。
- 20:10、22:10、23:40「每日更新保險」：那天還沒完整更新就補跑，23:40 還是沒有就推播到手機。
- 19:50、21:10、22:20「隔日沖紙上記錄」：上線版和投票版各挑一檔記下來（假錢），規則見 docs/overnight.md、docs/overnight-vote.md；已經記過就直接結束。
- 12:50、13:05「隔日沖 AI 版」：請 AI 挑一檔或不買，13:25 以前存好（假錢），規則見 docs/overnight-ai.md；還沒設定 AI 帳號就什麼都不做。
- GitHub 的排程常常晚好幾個小時，所以「後端保持醒著」這個常駐工作時間到了會直接去按上面這些。

休市日會自己發現沒有資料、馬上結束。

## 7.5 美股

美股另有一個「美股每日更新」，台灣時間週二到週六清晨 06:30 自動跑，用的是同一個 `DATABASE_URL`，不用另外設定，也不用 FinMind 金鑰（資料先用 yfinance，抓不到再用不帶金鑰的 FinMind）。兩個來源都還沒有前一晚的 QQQ 時，那次執行會變紅（GitHub 會寄信）：抓到的照存，下一次會自動往前補，網站上會寫資料停在哪天。美股休市不會變紅。

規則：QQQ 收盤站上 200 日線 1% 以上就持有 QQQ，跌破 200 日線 1% 以上就賣出放現金，中間維持原狀。「今天」頁的美股燈號就是這條；「策略回測」頁另外列 QLD 波動度版（模擬實驗）；TQQQ 波動度版已移除、每天不算，只留一行歷史數字對照。研究過程在 `research/us` 分支。

美股持倉直接在「持倉」頁輸入英文代號（QQQ、AAPL），新加的要等下一次美股更新才有收盤價。想馬上更新：Actions →「美股每日更新」→ Run workflow。

## 8. 開始用

- 打開 Pages 網址：「今天」頁有燈號、規則現在的狀態和照規則算的候選，不是買賣建議。
- 「持倉」頁輸入你手上的股票（代號、股數、成本），「今天」頁會列出規則現在的狀態（例如有沒有碰到你設的停損價），不會叫你買賣。
- 「策略回測」頁看模擬組合的比較（第三輪移除五種個股型態後剩 5 組）和個股走勢圖。

## 之後偶爾要做的事

- **完整資料庫**：「下載資料」每週末自動補抓新資料，加密後重存一份（Artifact 留 90 天），不用自己按。
- **重新回測**：手動跑「下載資料」完會接著跑「回測」（每週末自動的那次不會）。main 上只算不存，參數和網站上的回測數字先凍結；要換數字照 [revalidate-2027-01.md](revalidate-2027-01.md) 做。
- **收到 GitHub 的信說排程停用了**（repo 60 天沒有新的 commit 就會停）：「後端保持醒著」通常會自己打開。Actions 頁左邊點「每日更新」，如果上面還有 **Enable workflow** 就按下去；其他有排程的也看一下（每日更新保險、重算市場儀表板、美股每日更新、下載資料、備份你輸入的資料、後端保持醒著），停著的話更新和每天的備份都不會跑。
- **出問題時**：Actions 頁看「每日更新」最近一次的紅叉摘要。交易日晚上 8 點以後，只要少一天的收盤資料，網站就會寫「資料停在哪一天」。

## 還原備份（資料庫整個不見時才用）

「備份你輸入的資料」每天 23:50 把持倉、明細、賣出紀錄和網站設定加密存一份，留 90 天。行情不在裡面，會重抓；模擬帳戶只有設定，淨值和成交紀錄會重新開始。「資產」頁填的現金、信貸、風險線和每天的總數不在備份裡（repo 是公開的，加密檔誰都能下載），不見了要自己重填。

**只能還原到空的資料庫**：裡面已經有持倉、明細或賣出紀錄就會拒絕，不會蓋掉。不要為了還原去清掉還能用的資料庫，另外建一個新的。

1. 在 Neon 建一個新的空資料庫（同第 1 節），複製新的連線字串。先不要改 GitHub 和 Render 的設定，免得還沒還原就有東西寫進去。
2. Actions →「備份你輸入的資料」→ 要還原的那一次 → 最下面 **Artifacts** 下載，用 7-Zip 輸入 `DB_ZIP_PASSWORD` 的密碼解出 `user-data.json`。
3. 在自己電腦的 repo 資料夾開 PowerShell，先建好資料表，再還原：

   ```powershell
   pip install -e ".[web]"
   $env:DATABASE_URL = "新的連線字串"
   python -c "from twswing.web import db; db.init_db(db.get_engine())"
   python -m twswing.web.backup restore user-data.json --yes
   ```

   最後一行會印出各寫回幾筆，和備份那次執行摘要上的筆數對一下。
4. 把 GitHub secret 和 Render 的 `DATABASE_URL` 都換成新的，再照第 2 節跑一次「每日更新」（勾「第一次建資料庫」），接著手動跑一次「美股每日更新」。
5. 打開「持倉」頁核對股數和均價，沒問題就把電腦上的 `user-data.json` 刪掉（裡面沒有加密）。
