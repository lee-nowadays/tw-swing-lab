# 第七輪：使用者同意合併之後的上線順序（只是文件，不執行）

寫給：協調者和使用者。每一步都要使用者先說好才做；這份文件本身不會觸發任何東西。
成品分支：`r7-site`（含 r6-forward、r5-engine、r5-walk、r4-arch、r4-risk、r4-us 和第七輪網站兩批）。

**一句話**：先把修好的程式（r5-engine：模擬帳戶不再漏算股利）部署上去，**再**讓每天的自動更新恢復；順序反過來，1 月 0050 除息那天就會整批漏算（審查 S5）。

---

## 0. 1 月額度恢復那一刻要先注意的事（不管合併了沒）

GitHub Actions 的額度 1 月恢復後，**main 上的排程會自己開始跑**（`daily.yml` 平日 18:30／19:30／21:30、`dashboard.yml` 22:40、`us-daily.yml` 台北週二～六 06:30）。main 現在是舊程式：

- `web/paper.py` 舊版每天都查不到除權息（少算股利），1 月 0050 除息會漏；
- 會把已移除的型態（拉回轉強等）照舊算成候選、照舊推進模擬組合；
- `paper1_stocks`（核心加衛星）12/18 排好的單會成交，含已移除型態的 7765、6245。

所以：**使用者還沒同意合併前，額度恢復時先把 main 上的「每日更新」「儀表板」「美股每日更新」三個 workflow 停用**（GitHub 網頁 Actions → 選 workflow → Disable workflow）。這一步要使用者自己按，或使用者明確同意後由協調者用 `gh workflow disable` 做。停用不會刪任何資料，之後 Enable 就恢復。

同時：**不要跑「下載資料」workflow**（T-decisions-v3 B4：它成功後會由 `backtest.yml` 的 `workflow_run` 在 main 上 commit 結果檔，並對正式資料庫重算）。

---

## 1. 合併前（在分支上，不碰 main、不碰正式資料庫）

1. 推 `r7-site` 到 GitHub（推非 main 分支會觸發 `test.yml`，額度恢復後才跑）。等 `test.yml` 綠燈：
   - `test.yml` 會跑完整 `pytest`（含本機跑不了的 `test_web.py`、`test_paper_web.py`、`test_us_web.py`、`test_dashboard.py`，這些要 fastapi／sqlalchemy）。清單見第 5 節。
   - 注意：`test.yml` **不跑前端**。前端要另外在有 npm 的地方跑 `npm ci && npm test && npm run build`（第 5 節）。Cloudflare Pages 對非 main 分支會不會自動建預覽：未核實，推之前先看 Pages 設定。
2. r6 前瞻登記（`config/r6_forward_registration.json`＋`r6_reg.sha256`）照 spec-v3 4.1～4.4 單獨 commit。**登記前要先在成品分支重算三份鎖的 sha**：現在成品分支上的 `src/twswing/status.py`、`src/twswing/web/paper.py`、`src/twswing/web/daily.py` 和 r6 登記草稿（wt-r6 的 `config/r6_registration.draft.json`）記的 sha 不一樣（整合 r4-arch 的 BUCKET、第七輪第一批改 `daily.summary_text`）。哪一版才是要鎖的，由兩位審查角色決定後再登記；不要只改 sha 了事。
3. 登記檔的 `experiments.breakout.t_end`、`experiments.core_satellite.t_end` 要是 `2027-12-17`（B1），`qld_vol` 照原登記 `2027-06-17`；網站讀的 `config/forward_windows.json` 要一樣（`tests/test_r7_batch2.py::test_registration_file_agrees_when_it_exists` 在登記檔存在時會核對）。

## 2. 合併和部署（使用者說「好，合併」之後）

順序不能換：

1. **確認第 0 節的三個 workflow 是停用的**（或額度還沒恢復）。
2. 合併 `r7-site` → main。
3. Render 後端：`render.yaml` 是 `branch: main`、`autoDeploy: true`，合併後會自動重新部署。等 `/api/health` 回 ok，再打 `/api/forward`、`/api/today` 看新欄位（`holding_rules`、`etf_rule`、`notice`）有沒有出來。
4. Cloudflare Pages 前端：合併後會自動建 main。打開網站確認：「我的」預設是「今天要做的事」、有「前瞻檢查」分頁、今天頁沒有任何買賣卡。
5. **模擬帳戶的舊單**：使用者選好 (a) 開第 2 輪或 (b) 清掉舊單（見 `docs/r7/paper-reset-choice.md`）之後才做，而且要在第 3 節（恢復排程）**之前**：
   - (a)：在網站「模擬帳戶」頁按「用這個本金重新開始」（等於 `PUT /api/paper` 改本金）。
   - (b)：用 `twswing.paper_cleanup.purge_account_state` 算出清過的帳戶狀態，**先給使用者看要刪的單**，同意後再寫回資料庫（寫回的程式還沒寫，要另外寫、另外審；這一批只有純函式和測試）。
6. 修好股息算法的版本換上之後，網站帳戶從哪天開始補算，照 T-decisions-v3 B3（使用者說「換上」才做）；補算天數只揭露。

## 3. 恢復排程（部署確認好之後）

1. 先手動跑一次「每日更新」（`workflow_dispatch`，日期留空），看 log：
   - 模擬帳戶的帳本指紋這次會多一筆 `config_history`（`from`＝補跑的第一天），網站「模擬帳戶」頁的「帳本切換日」那句會變成「x/x 起換成修正後的算法和成本」。
   - log 裡 `paper1_stocks` 沒有成交 7765、6245（選 (b) 清掉的話），或帳戶是新的一輪（選 (a)）。
   - 資料追上之後，網站的「資料更新暫停到 1 月」公告會自動消失（`siteinfo.notice_state`）；要提早關就把 `config/site_notice.json` 的 `active` 改成 false。
2. 沒問題再 Enable「每日更新」「儀表板」「美股每日更新」三個 workflow。
3. 「下載資料」workflow 照 B4 一律不用；1 月下載歷史價格用研究分支上的 tag 觸發 workflow（B4 規格，另外寫、另外審）。

## 4. 回不去時怎麼辦

- 部署後網站壞掉：Render 和 Pages 都能回到上一個部署（各自的 Deploys 頁 → Rollback）。資料庫沒有改結構，回退不影響資料。
- 排程恢復後才發現問題：先 Disable 三個 workflow，再查；模擬帳戶的紀錄在資料庫裡不會被刪。

---

## 5. 1 月 Actions 恢復後要跑的測試清單

本機（沒有 fastapi／sqlalchemy／npm）只能跑一部分；下面這些要在推分支後的 `test.yml`，或任何有完整套件的環境跑。

### 5.1 後端（`pip install -e ".[dev]"` 之後 `python -m pytest -q`）

| 測試 | 本機能不能跑 | 看什麼 |
|---|---|---|
| 全部非 web 測試 | 能（第二批後本機 982 passed） | 要全綠 |
| `tests/test_web.py` | 不能（sqlalchemy） | `test_today_and_holdings`：`alerts` 一律空、`holding_rules` 有停損狀態；`test_no_alerts_for_real_money_etfs`；`test_paper_api`：核心加衛星期限 2027-12-17、帳本切換日那句；`test_forward_api`：三個實驗、兩條規則 |
| `tests/test_us_web.py` | 不能 | QQQ 持股只有規則狀態、`us.summary` 沒有買賣字；QLD 期限 2027-06-17、`note`；QQQ `confirm`；`research` 有 U1 |
| `tests/test_paper_web.py` | 不能 | 除權息入帳、帳本指紋（r5-engine）；`paper.view` 本身還是 status.py 的 6 個月（web/paper.py 鎖定不改，API 才換成 12 個月） |
| `tests/test_dashboard.py` | 不能 | 儀表板沒被這一批動到，照舊綠 |
| `tests/test_r5_walk.py::test_real_v_a_hashes_and_blobs` | 能 | status.py 等登記過的檔 blob 不變（這一批沒有改 status.py、sim/paper.py、web/paper.py、web/daily.py） |

### 5.2 前端（`cd frontend && npm ci`）

1. `npm test`（＝`node --test tests/*.test.js`）：本機已跑過，要全綠。
2. `npm run build`：**本機從沒 build 過**，這是 .vue 第一次真的被編譯。這一批改了 TodayView、DetailsView、PaperView、HoldingsView、MarketView、ExposureView、ScreenView、StockView、App、MeTabs，新增 ForwardView、Terms。本機只做過 `<script setup>` 的 `node --check` 和模板識別字的讀程式碼核對。
3. `npm run preview` 打開看：今天頁、前瞻檢查、模擬帳戶（帳本切換日、等你選的那一行）、策略回測的美股區（QQQ「待你確認有沒有照做」、QLD 說明、U1／S4 研究中）、持倉（每一檔下面是規則狀態，沒有「該賣」）、市場首頁最上面的今天卡。

### 5.3 上線後手動看一次（正式網站，只看不改）

- `/api/today`：`alerts` 是空的；`holding_rules` 沒有 0050／00631L；`us.summary` 是「規則目前是…」；`light_text` 沒有「可以買」。
- `/api/forward`：還沒有 `results/forward_status.json` 時是佔位；期限 2027-12-17／2027-06-17；狀態「1 月開始每天檢查」；整包沒有百分比。
- `/api/paper`：`accounts[].ledger.text`。
