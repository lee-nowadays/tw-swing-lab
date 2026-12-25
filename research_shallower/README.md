# 找大跌時跌得比較淺的 ETF 規則（2026-12-25，研究分支，沒有合併、沒有上線）

結論和比較表在 [REPORT.md](REPORT.md)，72 個設定的完整數字在 [RESULTS.md](RESULTS.md)，事前登記在 [PREREG.md](PREREG.md)，偏離在 [DEVIATIONS.md](DEVIATIONS.md)。
`independent/` 是只看規則文字的獨立重算，`review/` 是挑毛病的審查（都是 AI）。

重跑：行情檔不在 repo，用 `SHALLOW_DATA` 指到放行情的資料夾。
`python check_engine.py`（跟 main 修正後的引擎對帳）→ `python run.py tw`、`python run.py us` → 2003–2014 由 `.github/workflows/research-shallower.yml` 跑 `run_old.py` → `python gates.py` → `python mkresults.py`；`python posthoc.py ends`（或 grid、boot、misc）是看到結果後才加的檢查。
