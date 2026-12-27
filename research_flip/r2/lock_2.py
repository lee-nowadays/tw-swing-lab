"""鎖住段的獨立重算：recalc_1.py 原封不動，只換年份（見 FROZEN.md）。dev 欄＝2022～2024（核對用），val 欄＝2025 起。
沒有 LOCKBOX=1 時只把年份往前移（dev＝2018～2021、val＝2022～2024），用來測程式。"""
import os, sys
OPEN = os.environ.get("LOCKBOX") == "1"
s = open(os.path.join(sys.argv[2], "research_flip/r2/recalc_1.py")).read()
def rep(a, b, n):
    global s
    assert s.count(a) == n, (a, s.count(a)); s = s.replace(a, b)
rep('assert os.environ.get("LOCKBOX", "0") != "1"\n', "\n", 1)
if OPEN:
    rep('END = "2025-01-01"', 'END = "2100-01-01"', 1)
    rep("range(2018, 2025)", "range(2022, 2028)", 2)
    rep("Y >= 2018", "Y >= 2022", 1); rep("yr >= 2018", "yr >= 2022", 1)
    rep('("val", Y >= 2022)', '("val", Y >= 2025)', 2)
    rep("y >= 2022", "y >= 2025", 1); rep("(yr >= 2022))", "(yr >= 2025))", 1)
    rep("2021", "2024", 4)
sys.argv[0] = "recalc_1.py"
exec(compile(s, "recalc_1.py", "exec"))
