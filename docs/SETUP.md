# 上線設定清單

照順序做，全部用免費方案，大約 30～40 分鐘。做完每天打開網站就能看到「今天能不能買」。

整體長這樣：

- **GitHub Actions**：每天收盤後（台灣時間 18:30）抓資料、算燈號和買點，寫進資料庫。
- **Neon**：放網站要用的資料（近兩年行情和每天算好的結果，約 250 MB）。每天的更新在 GitHub 快取留一份近兩年的資料，只從 Neon 拿新的一天，免費方案每月 5 GB 的傳輸量用不完。完整的 2015 年起資料還是留在 `data/twswing.sqlite`，只給回測用。
- **Render**：後端 API（Python）。免費版 15 分鐘沒人用會睡著，第一次打開要等 30～60 秒。
- **Cloudflare Pages**：網頁（Vue），外面再包一層 **Cloudflare Access**，只有你的信箱登入得了。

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

## 6. Cloudflare Access：只讓你自己進得去

1. Cloudflare 左邊選 **Zero Trust**。第一次會請你取一個團隊名稱、選 **Free** 方案（50 人以下免費；Cloudflare 有時會要求填付款方式，選免費方案不會收費，要不要填由你決定）。
2. **Access → Applications → Add an application → Self-hosted**。
   - Application name：`tw-swing-lab`
   - Domain：填 Pages 的網址，例如 `tw-swing-lab.pages.dev`
   - 再加一筆 Domain：`*.tw-swing-lab.pages.dev`（擋住預覽版網址）
3. Policy：名稱 `只有我`，Action **Allow**，Include → **Emails** → 填你的 Gmail。
4. 登入方式用預設的 **One-time PIN** 就好：打開網站時輸入 Gmail，Cloudflare 寄驗證碼到信箱，登入一次可以用一段時間。
   （想改成按「用 Google 登入」，要另外在 Zero Trust 的 Settings → Authentication 加 Google，需要到 Google Cloud 建 OAuth 憑證，比較麻煩，不做也一樣安全。）
5. 存檔後用無痕視窗打開 Pages 網址，應該先看到 Cloudflare 的登入頁。

## 7. 打開每天自動更新

`.github/workflows/daily.yml` 裡的排程先關著。把這兩行前面的 `#` 拿掉後 commit 到 main：

```yaml
  schedule:
    - cron: "30 10 * * 1-5"   # 台灣時間週一到週五 18:30
```

（或跟我說「打開排程」，我幫你改。）之後每個交易日 18:30 自動更新；休市日它會發現沒資料就結束。

## 8. 開始用

- 打開 Pages 網址：「今天」頁有燈號、建議持股比例、今天可以買什麼。
- 「持倉」頁輸入你手上的股票（代號、股數、成本），該賣的時候「今天」頁會提醒。
- 「細節」頁看 10 組模擬組合的比較和個股走勢圖。

## 之後偶爾要做的事

- **重新回測**：Actions →「下載資料」重抓完整資料（約兩次 Run），抓完會自動跑「回測」，更新參數和網站上的回測數字。完整資料庫的 Artifact 只留 90 天，大約每季重抓一次就好。
- **出問題時**：Actions 頁看「每日更新」最近一次的紅叉摘要。網站「今天」頁如果寫資料超過 4 天沒更新，就是每日更新沒跑成功。
