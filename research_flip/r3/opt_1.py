"""第一關：2018～2024。輸出檔名結尾決定跑哪一組：rule、train、bag。"""
from opt_lib import *  # noqa: F403
g = front(sys.argv[1], "new")
assert g["X"]["locked"] and g["dt"][-1] < pd.Timestamp("2025-01-01")
bk = Book(g, {"dev": (2018, 2021), "val": (2022, 2024)})
variants(Fit(g), range(2018, 2025), bk, [sys.argv[3].split("_")[-1][:-5]])
bk.save(sys.argv[3], what="stage1")
