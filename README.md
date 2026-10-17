# tw-swing-lab

台股策略的回測與前瞻模擬工具，目前觀察的是 00631L 波段（D3、候選 D6）與 0050 定期定額（E2）。個股短線策略已在回測中淘汰。程式只產生訊號，不自動下單。

- 完整規格：[docs/SPEC.md](docs/SPEC.md)
- 現況與日後規劃：[docs/STATUS.md](docs/STATUS.md)

## 在 Windows 上安裝

1. 安裝 Python 3.12 以上：到 <https://www.python.org/downloads/> 下載安裝程式，安裝時**勾選「Add python.exe to PATH」**。
2. 下載這個專案：在 GitHub 頁面按 **Code → Download ZIP** 解壓縮，或用 `git clone`。
3. 在專案資料夾按右鍵 →「在終端機中開啟」，依序執行：

   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   pip install -e ".[dev]"
   copy .env.example .env
   ```

4. 用記事本打開 `.env`，在 `FINMIND_TOKEN=` 後面貼上你的 FinMind token。要在本機推送 Discord 才需要填 webhook 網址。

之後每次開新的終端機，都要先執行 `.venv\Scripts\activate`。

## 取得歷史資料

**方法一（建議）**：使用已經打包好的 `twswing.sqlite.zip`（資料至 2026-10-16，約 132 MB），解壓縮後放到 `data\twswing.sqlite`，再執行下面的下載指令補抓新的日期。

**方法二**：自己下載，免費版要跑約 6–7 小時，可隨時中斷，重跑會從斷點繼續：

```powershell
python -m twswing.data.download
```

已經有資料庫時，執行同一個指令只會補抓新的日期。

## 跑回測

```powershell
python -m twswing.backtest.run
```

報告會存在 `reports\` 資料夾（HTML，用瀏覽器打開）。重要的研究結論另外會推到 Discord 研究頻道。

- 預設只跑**樣本內**（2015–2021），用來調參數。
- **樣本外**（2022 至今）只能在參數凍結後跑一次：

  ```powershell
  python -m twswing.backtest.run --out-of-sample --confirm-frozen
  ```

規則參數（停損、持有天數、資金等）在 `src\twswing\config.py`。要改規則，先改 `docs\SPEC.md`。

## 每日訊號（D3，以及候選 D6、E2 模擬帳戶）

```powershell
python -m twswing.paper.d3            # 印出今天的訊號
python -m twswing.paper.d3 --notify   # 同時推送到 Discord 投資頻道（.env 要有 DISCORD_INVESTOR_WEBHOOK_URL）
```

GitHub Actions 會在週一至週五台灣時間 18:30 自動執行，並把模擬帳戶寫回 `paper/`。

每週最後一個交易日會加發週報（D3、D6 和回測正常範圍的比較、E2 定期定額模擬帳戶）。

盤前卡片（台指期夜盤、昨晚美股＋今天 D3、D6 的動作）在週一至週五台灣時間 07:45 自動推送，也可以手動執行：

```powershell
python -m twswing.paper.premarket --force   # 非交易日也產生，當成下一個交易日
```

需要在 GitHub repo 的 **Settings → Secrets and variables → Actions** 設定 `FINMIND_TOKEN`、`DISCORD_INVESTOR_WEBHOOK_URL`（投資頻道）和 `DISCORD_RESEARCH_WEBHOOK_URL`（研究頻道）。

## 研究結果

回測與研究的結論寫成 `research/<日期>-<主題>.json`，推上 GitHub 後，`.github/workflows/research.yml` 會自動把新增的檔案推到 Discord 研究頻道。要重送某個檔案，到 **Actions → 研究結果 → Run workflow** 填入檔名。

## 開發進度

- [x] 1. 資料層：歷史資料下載 → SQLite
- [x] 2. 回測引擎 + 策略 A／B／C + HTML 報告
- [x] 3. 樣本內調參 → 樣本外驗收（通過：D3 正二趨勢加碼）
- [x] 4. 前瞻模擬 + GitHub Actions + Discord 推播
- [x] 5. 觀察期工具：盤前卡片（台指期夜盤、美股）、週報、E2 模擬帳戶、候選 D6、Discord 投資／研究頻道
- [ ] 6. 觀察 3 個月（2026-10-16 起，到 2027-01 中）→ 決定是否小額真錢跟單

時間表、3 個月後要決定的事、可以研究的題目：見 [docs/STATUS.md](docs/STATUS.md)「日後規劃」。

## 測試

```powershell
python -m pytest
```
