# tw-swing-lab

台股個股短線波段策略的回測與前瞻模擬工具。程式只產生訊號，不自動下單。

完整規格：[docs/SPEC.md](docs/SPEC.md)

## 安裝

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env             # 填入 FINMIND_TOKEN
```

## 開發進度

- [ ] 1. 資料層：歷史資料下載 → SQLite
- [ ] 2. 回測引擎 + 策略 A／B／C + HTML 報告
- [ ] 3. 樣本內調參 → 樣本外驗收
- [ ] 4. 前瞻模擬 + GitHub Actions + Discord 推播
