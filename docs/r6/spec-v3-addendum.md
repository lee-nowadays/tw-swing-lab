# spec-v3 增補（依 A-review3 簽核條件）

只寫 A-review3 第四節 M1、M2、M3 改了 spec-v3 哪裡；其餘條文照 spec-v3。登記 commit 前生效。

---

## M1　R 不經 `StrategyConfig.load` 的移除清單（改 2.1、2.3、9）

- **2.1 R 第一句後加**：R 包裝用 `config_snapshot[id]` **直接建** `StrategyConfig`（`config_from_snapshot()`），**不經** `StrategyConfig.load` 的 `is_removed_pattern` 濾除；status.py `REMOVED_PATTERNS` 在 T0 的值凍結進快照。之後 status.py 加減移除清單不改 R。
- **2.3 C2 判法加一條測試**：把 breakout 加進 `REMOVED_PATTERNS` 後重跑 R，`ledger_sha` 不變。
- **9 known_biases 那句改成**：「status.py 在 R 的 import 閉包內，但 R 不讀它的移除清單（快照直建）；改狀態不影響 R 由 `ledger_sha` 重跑驗證。」

## M2　修正版上線前的即時運行與對帳（改 2.3 末段）

2.3 末段「沒合併 → …即時運行前置條件要等換上後才開始累計」改成：

> 沒合併 → 2.2 條件 1 照算（準時算完就算即時）；條件 2 的連續 60 個交易日只能從網站跑修正版那天起算。網站跑未修正引擎造成的對帳差異**不得**列為 2.2 的已知原因排除。

## M3　修 R 的錯：事前寫死的分類（改 2.3、3.3；新增函式 `r_fix_ok`）

`r_lock` 檔案的修改要算「修 R 的錯」（合格），必須同時滿足：

1. 附一個**只用合成資料或 T0 前資料**的測試；
2. 該測試在鎖定版（舊）**失敗**、修正版（新）**通過**；
3. 修正 commit 時間**早於**第一次用到那段前瞻帳本的判定（判定還沒用過那段 → 視為早於）。

- **合格** → 那段期間 E9 `undetermined` 直到修正版跑完，再**照修正版判**；報告標「程式修正後才判」。
- **不合格** → 照 2.3 新舊兩版都報、**取較嚴**；不准事後兩位簽例外。
- 3.3 `undetermined` 的「R 程式錯待修」只指上面合格的情形；2.3「除非兩位簽並寫 known_biases」對 `r_lock` 修改**不適用**（`judge_lock`、資料修正照舊）。
- 6.2 加：`r_fix_ok(test_result_old, test_result_new, commit_time, first_use_time, test_data_through, t0)`＋測試。
