# 第五輪 B 事前登記：長期＋量化架構的歷史演練

登記檔：`config/r5_b_registration.json`（本 commit 單獨提交，任何演練結果出來之前）。規格：第五輪 B 規格 v4（分析師定案、交易員確認）。

- 性質：描述性演練，回答「這套架構（account_policy＋adv3-amend1）在 2015-01-05～2026-12-16 真資料上會怎麼動」。不挑參數、不改門檻、不給推薦。
- 依據：adv3 修正 1 commit `11a393dd40ba3f6ef781985b970857f23d536967`（policy.py、account_policy.json 的 blob 記在登記檔）；`results/r4_risk.json` sha256 `501412d4…799ee6`；資料 sha256 照 r4 登記。
- 跑法：方案 A／B／C 主跑（D＝67.45% 固定）＋逐年 D 版（D_y＝1.5×100% 規則到前一年底的最大跌幅，上限版）合記 1 次試驗；假設線 X＝20、30、40、50、60 萬（B、C，只用主跑 D、去處現金）另存封存檔，記 0 次。
- 程式：`src/twswing/research/r5_walk.py`（之後的 commit），寫死這份登記檔的 sha256；輸出已存在就拒跑。
- 給看順序照登記檔 `disclosure`：第 2、3 題答完並 commit 前，只能回報驗證 pass/fail、雜湊、有沒有中止，不能有任何演練數字。
