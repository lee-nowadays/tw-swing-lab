# 第五輪 B 事前登記：長期＋量化架構的歷史演練

登記檔：`config/r5_b_registration.json`（本 commit 單獨提交，任何演練結果出來之前）。規格：第五輪 B 規格 v4（分析師定案、交易員確認）。

- 性質：描述性演練，回答「這套架構（account_policy＋adv3-amend1）在 2015-01-05～2026-12-16 真資料上會怎麼動」。不挑參數、不改門檻、不給推薦。
- 依據：adv3 修正 1 commit `11a393dd40ba3f6ef781985b970857f23d536967`（policy.py、account_policy.json 的 blob 記在登記檔）；`results/r4_risk.json` sha256 `501412d4…799ee6`；資料 sha256 照 r4 登記。
- 跑法：方案 A／B／C 主跑（D＝67.45% 固定）＋逐年 D 版（D_y＝1.5×100% 規則到前一年底的最大跌幅，上限版）合記 1 次試驗；假設線 X＝20、30、40、50、60 萬（B、C，只用主跑 D、去處現金）另存封存檔，記 0 次。
- 程式：`src/twswing/research/r5_walk.py`（之後的 commit），寫死這份登記檔的 sha256；輸出已存在就拒跑。
- 給看順序照登記檔 `disclosure`：第 2、3 題答完並 commit 前，只能回報驗證 pass/fail、雜湊、有沒有中止，不能有任何演練數字。

## 修訂 1（主跑前，2026-12-20）

修訂時沒有任何演練結果：`results/` 沒有任何 r5 檔，真資料主演練、逐年 D 版、X 格都還沒跑過，也沒看過任何演練數字。原登記 commit `6a2d92e` 保留不動；這次修訂單獨 commit，只改 `config/r5_b_registration.json` 和本檔。

原因：第五輪 B 程式審查（review/r5/B-codereview.md、B-codereview2.md）找到幾件規格字面沒寫、但會影響結果或揭露的執行細節。登記 `freeze.rule` 規定結果出來後一字不改，所以要進登記的必須在主跑前補。文字由分析師、交易員兩位同意定稿（B-codereview2.md、B-trader5.md、B-codereview3.md）。

改了什麼（只新增、不改原有條文的意思）：

- `limits` 新增 `"14"`：期滿併回、或半額期內再次觸發熔斷（hold0050）時，引擎補買比賣出晚一天、多一天現金的已知執行偏差，和它的成交標籤、events。
- `half_period` 新增 `"review_same_day_breaker"`（年度轉帳那天同一天收盤觸發熔斷，那年不做內部檢討）和 `"breaker_trade_label"`（使用者表第 8 項「熔斷造成的筆數」的定義）。這兩件是程式實作時定的判斷，事前登記，避免事後被說是看結果才定。
- `user_line_run` 新增 `"note_2015"`（使用者的線另跑的逐年 D 版加 H 時，2015 的揭露句；程式改成讀這句）和 `"dest_long_gate"`（轉長期另跑走補充登記，本檔不改）。
- `freeze.program` 句末補上驗證沒過或中止時的失敗紀錄、封存檔與重跑規則（和程式現有行為一致）。

程式 `src/twswing/research/r5_walk.py` 的 `REG_SHA256` 在下一個 commit 換成修訂後的雜湊。
