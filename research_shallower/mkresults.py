"""把 72 個設定全部列成表 → RESULTS.md。"""
import json
from pathlib import Path
H = Path(__file__).parent; J = lambda n: json.load(open(H / n))  # noqa: E731
tw, old, us, g = J("results_tw.json"), J("results_old.json"), J("results_us.json"), J("gates.json")
D = old["drag"]["0.025"]; f = lambda m: f"{m['cagr']*100:.1f} / {m['mdd']*100:.1f}"  # noqa: E731
NAME = {"P1": "封頂 1.5 倍", "P2": "封頂 1.5 倍＋跌破留一半現金", "P3": "跌破全換現金", "P4": "兩段退場（100、200 日線）", "P5": "兩段退場、留一半",
        "P6": "五條均線分批", "P7": "五條均線分批、退現金", "P8": "漲太多先減碼", "P9": "離高點 8% 先減碼", "P10": "只看波動", "P11": "波動＋均線", "P12": "每週慢慢加減", "P13": "台股、美股規則各半"}
L = ["# 72 個設定的完整結果", "", "每格是「年化 / 最大跌幅」，單位 %。2003–14 的正二是模擬的（每年扣 2.5%）。大跌四欄是加權高點到谷底那段賺賠。做法的定義在 PREREG.md。", "",
     "| 版本 | 全期 2015–26 | 2015–21 | 2022–26 | 2003–14 | 2020 | 2022 | 2024–25 | 2026 | 同跌幅多賺 | 套牢天數 | 每年交易天 |", "|" + "---|" * 12]
def row(n, v, o):
    e = v["full"].get("edge"); return f"| {n} | {f(v['full'])} | {f(v['sel'])} | {f(v['val'])} | {f(o) if o else '沒測'} | " + " | ".join(f"{x*100:.1f}" for x in v["falls"]) + f" | {'' if e is None else f'{e*100:+.1f}'} | {v['full']['underwater_days']} | {v['trades_per_year']:.1f} |"
for k, n in (("R0", "**現在的規則**"), ("0050", "**0050 一直抱**"), ("00631L", "**正二一直抱**")): L.append(row(n, tw["ref"][k], D[{"00631L": "2x"}.get(k, k)]))
for w in tw["lines"]["R0+現金"]:
    if w["w"] in (.7, .75): L.append(f"| **現在的規則 {w['w']:.0%}＋現金** | {f(w['full'])} | {f(w['sel'])} | {f(w['val'])} | | " + " | ".join(f"{x*100:.1f}" for x in w["falls"]) + f" | | {w['full']['underwater_days']} | 每月調 |")
for k, V in tw["versions"].items():
    for i, v in enumerate(V):
        o = D["versions"].get(k, [None] * 9)[i]
        L.append(row(f"**{k} {NAME[k]}**（過 {g['gates'][k]['n']} 關）" if i == 0 else f"{k}・{v['name']}", v, o))
L += ["", "「同跌幅多賺」＝跟「現在的規則少放一點錢」比，同樣的最大跌幅下每年多幾個百分點。", "", "## 六關", "", "| 版本 | " + " | ".join(next(iter(g["gates"].values()))["pass"]) + " |", "|" + "---|" * 7]
for k in g["rank"]: L.append(f"| {k} {NAME[k]} | " + " | ".join("過" if x else "沒過" for x in g["gates"][k]["pass"].values()) + " |")
L += ["", f"只看 2015–2021 會挑到：{g['sel_pick']} {NAME[g['sel_pick']]}，後來 2022–26 是 {f(tw['versions'][g['sel_pick']][0]['val'])}。", "", "## 美股（自己的 200 日線，2 倍是合成的）", "",
      "| | " + " | ".join(us) + " |", "|" + "---|" * 6, "| 現在的規則 | " + " | ".join(f(x["R0"]) for x in us.values()) + " |", "| 1 倍一直抱 | " + " | ".join(f(x["1x"]) for x in us.values()) + " |"]
for k in NAME:
    if k != "P13": L.append(f"| {k} {NAME[k]} | " + " | ".join(f(x["versions"][k][0]) for x in us.values()) + " |")
(H / "RESULTS.md").write_text("\n".join(L) + "\n")
