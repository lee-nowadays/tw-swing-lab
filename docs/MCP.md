# MCP 連接器：讓 Claude 查資料、跑每日更新

`mcp/` 是一個 Cloudflare Worker。加到 Claude 當自訂連接器後，Claude（包括每天的雲端排程）可以：

| 工具 | 做什麼 |
|---|---|
| `get_today` | 今天的燈號、建議投入、可以買的名單（唯讀） |
| `get_data_freshness` | 資料更新到哪天（唯讀） |
| `list_holdings` | 持倉和該賣的提醒（唯讀） |
| `run_daily_update` | 按 GitHub Actions 的「每日更新」；今天的資料已經完整時不重跑（除非 `force`），同時只會有一個在跑 |
| `get_update_status` | 每日更新跑到哪裡（`wait_seconds` 最多 50 秒內等它跑完），跑完附上資料日期 |

登入：連接時會開一個頁面，輸入網站同一組密碼。讀資料走 Render 後端（帶 API_KEY），和網站一樣。
每日更新本身還是在 GitHub Actions 跑（公開 repo 免費、有本機資料快取），連接器只負責按下去和看結果。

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
npx wrangler deploy                       # 第一次會自動建好 KV
```
（`secret put` 在 Worker 還不存在時會先建一個空的 Worker，沒關係。）

**只用瀏覽器：** Workers & Pages → Create → Import a repository → 選 `tw-swing-lab`，
根目錄填 `mcp`，部署指令 `npx wrangler deploy`。建好後到這個 Worker 的 Settings → Variables and Secrets，
加三個 Secret：`SITE_PASSWORD`、`API_KEY`、`GITHUB_TOKEN`，再重新部署一次。

### 3. Claude
claude.ai → Customize → Connectors → Add custom connector，網址填 `MCP_RESOURCE` 那個網址，
按連接、輸入網站密碼。雲端排程要能自己跑，`run_daily_update` 和 `get_update_status` 的權限設成允許。

## 本機測試
`npx wrangler dev` 後用 MCP Inspector 連 `http://localhost:8787/mcp`；`.dev.vars` 放 `SITE_PASSWORD`、`API_KEY`、`GITHUB_TOKEN`（不進 git）。
