# 外部排程設定（cron-job.org）

GitHub 自己的排程常常延遲一兩個小時，甚至沒有觸發（2026-10-19 盤前卡片 09:40 才執行，晚上的排程都沒來）。改用免費的 [cron-job.org](https://cron-job.org) 準時呼叫 GitHub，請它執行 workflow。GitHub 的排程保留當備援：誰先到就用誰的，程式會自動略過重複的那次，不會收到兩張卡片。

整個設定約 10 分鐘，手機瀏覽器就可以完成。

## 1. 建立 GitHub token（只能觸發這個 repo 的 workflow）

1. 用瀏覽器打開 <https://github.com/settings/personal-access-tokens/new>（GitHub App 不能建立 token）。
2. 填寫：
   - **Token name**：`tw-swing-lab 排程`
   - **Expiration**：選最長的期限。到期前 GitHub 會寄信提醒，到時再換一組。
   - **Repository access**：選 **Only select repositories**，勾 `lee-nowadays/tw-swing-lab`
   - **Permissions** → **Repository permissions** → **Actions**：選 **Read and write**（其他都不用動）
3. 按 **Generate token**，複製 `github_pat_` 開頭的那串字。**只會顯示這一次**，先貼到記事本。

這組 token 只能觸發、查看這個 repo 的 workflow，不能讀程式碼或改設定。**不要貼到聊天裡**，只貼在 cron-job.org。

## 2. 在 cron-job.org 建立 4 個排程

1. 到 <https://console.cron-job.org/signup> 免費註冊並登入。
2. 按 **CREATE CRONJOB**，每個排程填法如下（只有標題、網址、時間不同）：

| 標題 | 網址最後一段 | 時間（週一至週五） | Crontab expression |
|---|---|---|---|
| 盤前卡片 | `premarket.yml/dispatches` | 07:45 | `45 7 * * 1-5` |
| 收盤卡片 | `daily-signal.yml/dispatches` | 18:30 | `30 18 * * 1-5` |
| 回測資料 | `market-data.yml/dispatches` | 19:05 | `5 19 * * 1-5` |
| 收盤卡片備援 | `daily-signal.yml/dispatches` | 19:20 | `20 19 * * 1-5` |

**COMMON 分頁**

- **Title**：上表的標題
- **URL**：`https://api.github.com/repos/lee-nowadays/tw-swing-lab/actions/workflows/` 加上表的「網址最後一段」，例如盤前卡片是
  `https://api.github.com/repos/lee-nowadays/tw-swing-lab/actions/workflows/premarket.yml/dispatches`
- **Save responses in job history**：打開（出錯時可以看到 GitHub 回了什麼）
- **Execution schedule**：選 **Custom**，在下面的 **Crontab expression** 填上表最後一欄（分 時 日 月 星期；`1-5` 是週一到週五）。右邊的 Next executions 應該只出現週一到週五的那個時間
- 時區：Next executions 下面要寫 `Asia/Taipei`，不是的話到帳號設定改
- **NOTIFICATIONS 分頁**：打開執行失敗時通知（token 到期或設定錯誤時會寄信給你）

**ADVANCED 分頁**

- **Request method**：`POST`
- **Headers**：按 ADD 加四行

| Key | Value |
|---|---|
| `Authorization` | `Bearer ` 加上剛剛的 token（Bearer 後面有一個空格） |
| `Accept` | `application/vnd.github+json` |
| `X-GitHub-Api-Version` | `2022-11-28` |
| `Content-Type` | `application/json` |

- **Request body**：

```json
{"ref":"main","inputs":{"scheduled":"true"}}
```

按 **CREATE** 儲存。第一個建好後，其他三個可以從列表用複製（Clone）的方式建立，只改標題、網址和時間。

## 3. 測試

在 cron-job.org 每個排程的選單按 **TEST RUN**：

- 結果是 **204 No Content** 就是成功；到 GitHub 的 **Actions** 頁面會看到一筆新的執行。
- 測試時不會亂發卡片：今天已經送過的會自動略過，盤前卡片在 13:30 收盤後也不會送。
- **401**：token 貼錯或少了 `Bearer `；**403**：Actions 權限沒有選 Read and write；**404**：網址打錯，或 token 沒有勾這個 repo；**422**：Request body 打錯。

## 運作方式（給開發者）

- `scheduled=true` 的 `workflow_dispatch` 當成排程處理：跑 `.github/scripts/already_ran_today.py` 檢查今天是否已執行過，而且不加 `--force`（非交易日略過）。
- 盤前卡片與回測資料加 `--manual`：今天只要有一次成功（排程、手動或外部排程）就略過後面的。收盤卡片由程式自己判斷：狀態檔已是今天就略過（`twswing.paper.d3.already_done`）。
- GitHub 原本的排程（07:45／08:05、18:30／19:20、19:05／19:50）保留當備援。
