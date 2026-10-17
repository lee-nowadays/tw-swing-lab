# 專案現況（交接用）

> 給接手的 Claude 或開發者看的現況摘要。規則與決策的完整紀錄在 [SPEC.md](SPEC.md) 的「決策紀錄」。最後更新：2026-10-17（盤前卡片、E2 模擬帳戶、週報）。

## 與使用者協作的約定

- **一律用繁體中文回覆**（使用者多次要求）。
- 使用者用 Windows、在手機上看 Discord。決策用編號問題（Q1、Q2…）附建議答案詢問，使用者通常回「yes」或改個別題號。
- 模擬資金每個策略各 50 萬。手續費折扣不確定（使用者說是「98 戶」，可能是固定折扣），先用 6 折。

## 目前階段

**第 4 階段：D3 前瞻模擬（2026-10-16 起，觀察 3 個月）**，以「行為與回測一致」為標準，期間不開發新策略、不調整 D3。

- **候選 D6 一次買滿**（2026-10-17 加入）：與 D3 同樣看 40 日均線，但站上就全部資金買進。使用者不怕回撤、想賺得比 0050 多。與 D3 並行模擬，各自 50 萬，起始日 2026-10-16。
- 唯一通過樣本內＋樣本外的策略：**D3 正二趨勢加碼**（00631L，加權指數 40 日均線，分 3 份，新一次超賣加碼，平均成本 −30% 停損）。
- 長期投資建議：**E2 0050 定期定額**，Discord 每月第一個交易日前一天提醒。E2 也有模擬帳戶：50 萬分 3 期，2026-11-02、12-01、2027-01-04 各買一期，配合 3 個月的觀察期。
- 美股：**只當參考資訊**。07:45 盤前卡片顯示台指期夜盤、昨晚美股與今天的 D3 動作。把美股當交易訊號的 D4（暫停買進）、D5（先賣出）在樣本內沒有通過，D3 不受影響。
- 個股策略 A／B／C 及改版 A2／B2／C2 已淘汰（成本約 0.67%／來回吃掉優勢）。D1、D2、E3 未通過。
- **樣本外資料（2022～2026-10-16）已用掉**：新策略只能用 2015～2021 開發，再以前瞻模擬驗證。

## 系統

| 項目 | 位置／說明 |
|---|---|
| 規格 | `docs/SPEC.md` |
| 回測 | `python -m twswing.backtest.run --strategies A,B,C`（D1,D2,D3／E），報告存 `reports/` |
| 每日訊號 | `python -m twswing.paper.d3 [--notify] [--force]`（同時跑 D3、D6、E2）；狀態 `paper/d3_state.json`（D6 在 `d6`、E2 在 `e2`）、每日資產 `paper/d3_history.csv`、`paper/d6_history.csv` |
| 排程 | `.github/workflows/daily-signal.yml`，週一至週五台灣 18:30；手動觸發時加 `--force` |
| 盤前卡片 | `python -m twswing.paper.premarket [--notify] [--force]`；`.github/workflows/premarket.yml`，週一至週五台灣 07:45，夜盤或美股資料未更新時每 5 分鐘重查到 08:20 |
| 週報與 E2 | 18:30 的 D3 工作在本週最後一個交易日加發週報；E2 模擬帳戶一起每天重跑。正常範圍表 `paper/d3_expectations.csv`（`python -m twswing.paper.expectations` 產生，需本機資料庫） |
| Discord | embed 卡片：標題是明日動作、色條綠／紅／灰、欄位為大盤／持倉／模擬帳戶／同期 0050 |
| 資料庫 | `data/twswing.sqlite`（不進 git，資料至 2026-10-16，約 400 MB；壓縮檔已直接傳給使用者） |
| 美股資料 | `us_prices` 表（費半、台積電 ADR、那斯達克、標普 500、VIX，2014-06 起）；紐約證交所休市日曆在 `src/twswing/data/us.py`，已與 2014–2026 實際資料比對一致 |
| 研究結果 | `research/*.json` → `.github/workflows/research.yml` → Discord 研究頻道（只送新增的檔案） |
| 測試 | `python -m pytest`（99 個） |

## 環境限制（雲端 session）

- GitHub：可推送程式與 workflow；**不能**建立 Release、不能設定 Actions secrets（使用者已自行設定 `FINMIND_TOKEN`、`DISCORD_INVESTOR_WEBHOOK_URL`（投資頻道，原 `DISCORD_WEBHOOK_URL`）、`DISCORD_RESEARCH_WEBHOOK_URL`（研究頻道））。
- 網路白名單：`api.finmindtrade.com`、`finmind.github.io`、`openapi.twse.com.tw`、`www.tpex.org.tw`。證交所 OpenAPI 會擋雲端 IP。
- FinMind 免費註冊會員每小時 600 次，偶有暫時性 402；FinMind 也提供美股（`USStockPrice`，含 `^GSPC`、`^IXIC`、`^SOX`、`^VIX`、`TSM`）。
- 背景工作最長 2 小時；容器閒置時可能重啟，未受追蹤的程序會消失（檔案會保留）。

## 進行中

- **觀察盤前卡片**：FinMind 沒有公告美股與夜盤資料的更新時間。第一次排程是 2026-10-19（一）07:45，要確認卡片裡有夜盤和 10/16 的美股收盤；如果常常出現「美股資料尚未更新」，再考慮換資料來源或調整時間。
- 美股規則 D4／D5 已結案（見 SPEC 決策紀錄），之後若要再研究美股訊號，一樣只能用 2015–2021 開發、以前瞻模擬驗證。
- 使用者選擇的後續方向（2026-10-17）：先做觀察期工具（夜盤、E2、週報，已完成）。之後可研究：0050 + D3 資金配置、月營收選股（都只能用 2015–2021 開發）、記錄實際成交價（真錢跟單前）。
- **12 月底注意**：FinMind 的交易日曆目前只到 2026 年底。12/31 的月初提醒與週報需要 2027 年的日曆（判斷下一個交易日），若屆時還沒更新，那天不會出現提醒。E2 第 3 期本身照實際交易日成交，不受影響。
- **回報方式**（2026-10-17 決定）：使用者不會打開 HTML 報告，不要再傳 HTML。重點直接寫在回覆裡，並把研究結論寫成 `research/<日期>-<主題>.json`（格式見 `src/twswing/research.py`），推上 main 後由 `.github/workflows/research.yml` 推到 Discord 研究頻道。
