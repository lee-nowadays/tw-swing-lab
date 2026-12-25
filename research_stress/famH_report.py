"""把 scratch/famH 的各段彙總合成 out/famH.json，並印出登記標準的失效表。"""
import glob
import json
from pathlib import Path

import stresslib as S

I = Path("/home/claude/scratch/famH"); L = lambda n: json.loads((I / f"{n}.json").read_text())  # noqa: E731


def merge(pat):
    ds = [json.loads(Path(f).read_text()) for f in sorted(glob.glob(str(I / pat)))]
    o = {"cuts": sum(d["cuts"] for d in ds), "days": ds[0]["days"], "stocks": ds[0]["stocks"], "first_cut": min(d["first_cut"] for d in ds), "last_cut": max(d["last_cut"] for d in ds), "truncation": {}, "live_600day_window": {},
         "engine": {k: sum(d["engine"][k] for d in ds) for k in ("cuts", "cuts_with_different_trades", "trades_compared")}}
    for d in ds:
        for a, b in (("truncation", d["truncation"]["fields"]), ("live_600day_window", d["live_600day_window_last_row"]["fields"])):
            for k, v in b.items():
                x = o[a].setdefault(k, {})
                for q, n in v.items():
                    x[q] = x.get(q, 0) + n
    return o


h2, h5, h4 = L("h2"), L("h5"), L("h4")
tab = {}
for fam, cells in (("H2 成交時點", h2["cells"]), ("H5 修資料異常", h5["cells"])):
    for per in ("全期", "2015–21", "2022–26"):
        c = [v for k, v in cells.items() if k.endswith("｜" + per)]
        for f in ("F1_return", "F2_sharpe", "F3_crash", "F4_timing"):
            n = sum(x[f] for x in c); tab[f"{fam}｜{per}｜{f}"] = {"失效": n, "總格": len(c), "比例": n / len(c), "分級": S.grade(n / len(c))}
out = {"grades": tab, "H1": {"R0": L("h1_r0"), "美股個股": merge("h1_us_r5_*.json"), "美股個股（舊引擎開關，1/6 的切點）": merge("h1_us_legacy_*.json"), "人造台股": merge("h1_syn_*.json"),
                             "收盤跌破均線不一致的抽查": "14 個切點 55 格（美股 6、人造 49）全部是收盤剛好等於均線的浮點數平手，相對差最大 2.2e-16", "對照（故意偷看）": L("h1_control")},
       "H2": h2, "H2_固定比例起點對齊（登記外）": L("aligned"), "H3": L("h3"), "H3_停牌換標的引擎錯誤": L("halt_bug"), "H3_2015暖身期": L("warmup"),
       "H4": {**h4, "下市股（取自 research/desk-strategies 分支 research_desk/review/results_actions.json）": L("review_results_actions")}, "H5": h5, "漏一天加權": L("loo"), "verify": L("verify")}
(Path(__file__).parent / "out" / "famH.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float))
for k, v in tab.items():
    print(k, v)
for k in ("美股個股", "人造台股"):
    print(k, {a: b for a, b in out["H1"][k].items() if a not in ("truncation", "live_600day_window")}); print({a: (b["mismatch"], b["checked"], b.get("signals")) for a, b in out["H1"][k]["truncation"].items()}); print({a: (b["mismatch"], b["checked"]) for a, b in out["H1"][k]["live_600day_window"].items() if b["mismatch"]})
