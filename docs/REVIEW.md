# 每週複盤清單（給排程的 Claude）

每週五 19:40（台灣時間）由排程喚醒，照這份清單檢查一週的狀況，寫一張複盤卡片推到 Discord 研究頻道。每天的機械式複盤已經在 18:30 收盤卡片裡（`今日複盤` 欄位），週複盤負責**整理一週、找出不對勁的地方**。

## 規則

- 一律繁體中文。卡片寫法照 [STATUS.md](STATUS.md)「協作約定」：中文策略名稱、不用代號、不寫過往決策、數字用 `table` 欄位對齊。
- **只讀不改**：不要修改程式、規則、狀態檔或文件；發現問題寫在卡片裡，等使用者決定。唯一要新增的檔案是複盤卡片。
- 不要呼叫 FinMind（這個對話沒有 token）；資料都在 repo 裡，由 GitHub Actions 每天更新。
- 用 Python 計算數字，不要用心算。

## 步驟

1. **準備**：`git pull origin main`，`pip install -e . -q`。本週 = 本週一到今天；本週的交易日以 `data/market/prices.csv` 中 `TAIEX` 的日期為準。整週休市時寫一張簡短卡片說明即可。

2. **系統檢查**：
   ```bash
   gh run list --repo lee-nowadays/tw-swing-lab --limit 50 --json workflowName,conclusion,createdAt,event
   ```
   本週每個交易日，「每日訊號」「盤前卡片」「回測資料更新」都應該各有至少一次成功的排程執行（event 為 `schedule`）。每個 workflow 一天排好幾個時間，已經做過的會略過但也顯示成功；收盤卡片可能在隔天早上 06:20、07:10 補送。列出失敗、整天都沒有排程執行，或盤前卡片 09:00 以後才執行、收盤卡片隔天早上才補送的日子（看 `paper/d3_state.json` 的 `sent_on` 是否晚於 `date`）。`paper/d3_state.json` 的 `date` 應該是本週最後一個交易日。

3. **模擬帳戶**（`paper/d3_state.json`、`paper/d3_history.csv`、`paper/d6_history.csv`、`paper/d10_history.csv`）：
   - 正二分批：`d3_history.csv` 的 `equity`；正二滿倉：`d6_history.csv` 的 `equity`；正二交叉：`d10_history.csv` 的 `equity`；0050＋正二各半：`(d6 的 equity + d6 的 benchmark_0050) / 2`；0050 一直抱：`benchmark_0050`。
   - 算每個帳戶的本週報酬、自 10/16 起的累計報酬、期間最大回撤。
   - 正常範圍：`paper/d3_expectations.csv`、`paper/d6_expectations.csv`、`paper/d10_expectations.csv`，天數 = history 筆數 − 1，報酬在 `ret_p10`～`ret_p90` 之間、最大回撤不低於 `mdd_p10` 才算正常。
   - 本週的買賣：賣出看狀態檔 `trades`（`exit_date` 在本週）；買進從 `holding` 由 0 變 1、或持股份數增加判斷。

4. **成交核對**：本週有買賣時，模擬成交價應約等於當天 00631L 開盤價 × (1 ± 0.1%)（`data/market/prices.csv` 的原始開盤價；狀態檔的 `entry_price` 是含手續費的平均成本，只能大略比對）。對不上就列出來。

5. **市場**（一兩行就好）：加權指數本週漲跌、週五收盤離 40 日均線多遠；00631L 本週漲跌；美股本週（`data/market/us_prices.csv` 的費城半導體 `^SOX`、標普 500 `^GSPC`）。

6. **下週注意**：
   - 加權指數離 40 日均線不到 2%：可能觸發買進或全部賣出。
   - 月線（20 日均線）離季線（60 日均線）不到 1%：正二交叉可能買進或全部賣出。
   - 持股離停損（平均成本 −30%）的距離。
   - 下週有沒有月初（0050 定期定額）、有沒有休市。

## 卡片

寫成 `research/<今天日期>-weekly-review.json`（格式見 `src/twswing/research.py`），例如：

```json
{
  "text": "週複盤｜10/19～10/23：系統正常，各策略在正常範圍內",
  "cards": [{
    "title": "🗓️ 週複盤｜10/19～10/23",
    "description": "✅ 系統正常，各策略在正常範圍內\n本週正二分批與正二滿倉在 10/19 開盤買進",
    "color": "info",
    "fields": [
      {"name": "💰 本週｜累計（自 10/16 起）", "table": {"columns": ["", "", ""], "rows": [["+1.2%", "+1.2%", "正二分批"]]}},
      {"name": "🔧 系統與成交", "value": "5 個交易日的排程都成功\n成交價都等於開盤價＋0.1%"},
      {"name": "🌡️ 市場", "value": "加權 +2.1%，週五站上 40 日均線 +3.0%\n費半 −1.5%"},
      {"name": "👀 下週注意", "value": "11/2（一）0050 定期定額第 1 期"}
    ]
  }]
}
```

- 有問題時 `color` 用 `warning`，說明第一行用 ⚠️ 開頭寫出問題。
- `table` 的第一列若不需要標題，`columns` 填空字串；金額與百分比放前面，名稱放最後一欄。

完成後：

```bash
python -m twswing.research research/<檔名>.json        # 檢查格式與長度
git add research/<檔名>.json
git commit -m "週複盤 <今天日期>"
git pull --rebase origin main && git push origin main  # 推上 main 後研究頻道會自動收到
```
