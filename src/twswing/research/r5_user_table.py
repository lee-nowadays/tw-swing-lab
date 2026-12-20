"""第五輪 B：使用者表（4.1）另外產生，只讀已鎖定的 results/r5_b_replay.json，不重跑、不改主檔。

為什麼另外產生：主檔裡的 user_table 字串（主跑時由 r5_walk.user_table 產生）有兩欄的顯示會讓使用者讀錯，
兩位交叉驗證（B-verify-analyst.md、B-verify-trader.md）都列為必改：
  第 3 欄「全期離 D 最近」：原本只看熔斷外（mode＝normal）的日子，碰過 D 的版本顯示的是碰線前的距離，
    跟第 2 欄「碰到幾次」對不起來。登記寫「全期」，這裡照全期算：碰過 D 就寫實際最深超過 D 多少、哪天。
  第 9 欄「和不分兩份比」：原本是 drop 相減（跌幅是負數），正數＝本方案跌得比較少，跟第 6 欄（跌幅寫成正的萬元）
    方向相反；沒標單位；四捨五入後會出現 -0.0。這裡改成「本方案跌幅 − 對照跌幅（萬元）」，正＝跌得比較多，
    和第 6 欄同方向，四捨五入後是 0 一律寫 0.0。
欄位、順序（照登記 user_table_fields）、A→B→C、固定附文（Q1 句、逐年 D 版上限句、限制 1、2、3、5）都照舊；
主檔裡原本的 user_table 留著，以本模組產生的 results/r5_b_user_table.json 為準。

第 3 欄全期怎麼只從主檔算：熔斷外的日子 = 主檔 Q1.closest_to_D（程式逐日算過）；熔斷中的日子主檔沒有逐日跌幅，
只有事件當天收盤的 ctx_dd。每一段碰 D 的熔斷都要證明事件裡最深那天就是整段最深，證不出來就丟錯、不猜：
  熔斷中最高點凍結（P），每天跌幅＝1 − nav/P。若某個 Q4 量化單位淨值期間 p 滿足
  (a) p 的低點日在這段熔斷內，且那天有當天收盤的事件、ctx_dd 和 |p.drop| 相同；
  (b) p 的高點日不晚於觸發日；(c) p 的期間涵蓋到恢復日（p 的回復日不早於恢復日，或 p 是到資料最後一天的期間）；
  (d) 這段熔斷內 D 沒換（D_changes 生效日不在段內，事件的 ctx_D 都相同）；
  則 p 的高點值＝P（由 (a) 兩個跌幅相等），段內每天 p 的期間跌幅 ≥ 1 − nav/P，所以整段最深＝|p.drop|，
  最深超過 D＝|p.drop| − D，日期＝p 的低點日。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from twswing.research import r5_walk as W
from twswing.sim.policy import EPS

SOURCE_PATH = W.RESULT_PATH
SOURCE_SHA_PATH = W.SHA_PATH
OUT_PATH = W.ROOT / "results" / "r5_b_user_table.json"
TOL = 1e-12
# 這些期間一路到資料最後一天（r5_walk.periods：all、from、out_of_sample 都是 s.loc[起點:]）
TO_END_PERIODS = ("all", "from_2015_11_02", "out_of_sample")

REASON = ("以本檔為準。主檔 results/r5_b_replay.json 的 user_table 欄位保留不改（主檔已鎖定，不重跑、不改），"
          "但它有兩欄的顯示會讓使用者讀錯，兩位交叉驗證列為必改：第 3 欄「全期離 D 最近」原本只算熔斷外的日子，"
          "碰過 D 的版本顯示碰線前的距離，和第 2 欄對不起來，本檔照登記算全期，碰過 D 就寫實際最深超過多少；"
          "第 9 欄「和不分兩份比」原本正數＝跌得比較少，和第 6 欄方向相反、沒標單位、會出現 -0.0，"
          "本檔改成本方案跌幅減對照跌幅（萬元，正＝跌得比較多），和第 6 欄同方向，四捨五入為 0 寫 0.0。"
          "只改顯示，數字全部從主檔讀。")


class RenderError(RuntimeError):
    """主檔的資料不夠證明要顯示的值（例如熔斷中最深那天不在事件裡）：不猜，丟錯。"""


# ---------------------------------------------------------------- 數字格式（不出現 -0.0）

def f1(x: float) -> str:
    s = f"{x:.1f}"
    return "0.0" if s in ("-0.0", "0.0") else s


def s1(x: float) -> str:
    """帶正負號，四捨五入後是 0 一律寫 0.0（不寫 +0.0、-0.0）。"""
    s = f"{x:+.1f}"
    return "0.0" if s in ("-0.0", "+0.0") else s


# ---------------------------------------------------------------- 第 3 欄：全期離 D 最近

def _episode_min_gap(r: dict, ep: dict) -> dict:
    """一段碰 D 的熔斷（觸發日～恢復日）裡 D − 跌幅 的最小值（負＝超過 D）。證不出整段最深就丟錯。"""
    q1 = r["Q1"]
    trig, rec = ep["trigger"], ep["recover"]

    def inside(d: str) -> bool:
        return d >= trig and (rec is None or d <= rec)

    days = [e for e in r.get("events", [])
            if e.get("ctx_at") == "當天收盤" and e.get("ctx_dd") is not None and e.get("ctx_D") is not None
            and inside(e["date"])]
    days += [{"date": t["date"], "ctx_dd": t["dd_close"], "ctx_D": t["D_in_effect"]}
             for t in q1.get("first_triggers", []) + q1.get("restarts", []) if t["line"] == "D" and inside(t["date"])]
    if not days:
        raise RenderError(f"熔斷 {trig} 段內沒有任何當天收盤的跌幅紀錄")
    Ds = {e["ctx_D"] for e in days}
    if len(Ds) != 1:
        raise RenderError(f"熔斷 {trig} 段內 D 不只一個值，不能只用最深跌幅判斷")
    changes = [c for c in q1.get("D_changes", []) if c.get("effective") and trig < c["effective"] <= (rec or "9999")]
    if changes:
        raise RenderError(f"熔斷 {trig} 段內 D 有換")
    D = Ds.pop()
    deepest = max(days, key=lambda e: e["ctx_dd"])
    proved = False
    for name, p in r["Q4"]["quant_unit_nav"].items():
        if not isinstance(p, dict) or p.get("trough") is None or name.endswith("_reviewer_only"):
            continue
        covers_end = name in TO_END_PERIODS or (rec is not None and p.get("recovered") is not None
                                                 and p["recovered"] >= rec)
        if (p["trough"] == deepest["date"] and abs(-p["drop"] - deepest["ctx_dd"]) <= TOL
                and p["peak"] is not None and p["peak"] <= trig and covers_end):
            proved = True
            break
    if not proved:
        raise RenderError(f"熔斷 {trig} 段：主檔沒有逐日跌幅，證不出事件裡最深那天就是整段最深")
    return {"gap": D - deepest["ctx_dd"], "date": deepest["date"], "D": D}


def closest_all_period(r: dict) -> dict:
    """全期（熔斷外＋熔斷中）D − 跌幅 最小的那天。熔斷外用主檔 closest_to_D；熔斷中用 _episode_min_gap。"""
    q1 = r["Q1"]
    eps = q1["episodes"]
    if any(e["line"] != "D" for e in eps):
        raise RenderError("有 D 以外的熔斷段（H），這張表沒定義")
    cands = []
    if q1["closest_to_D"] is not None:
        c = q1["closest_to_D"]
        cands.append({"gap": c["gap"], "date": c["date"], "D": c["D"]})
    cands += [_episode_min_gap(r, ep) for ep in eps]
    if not cands:
        return None
    best = min(cands, key=lambda x: (x["gap"], x["date"]))
    touched = bool(q1["touched_D"])
    if touched != (best["gap"] <= EPS) or touched != bool(eps):
        raise RenderError("第 2、3 欄對不起來：碰 D 的紀錄和全期最近距離的正負不一致")
    return {**best, "touched": touched}


def closest_text(r: dict) -> str:
    c = closest_all_period(r)
    if c is None:
        return "—"
    if c["touched"]:
        return f"碰過 D：最深超過 {f1(-c['gap'] * 100)} 個百分點（{c['date']}）"
    return f"{f1(c['gap'] * 100)} 個百分點（{c['date']}）"


# ---------------------------------------------------------------- 第 9 欄：和不分兩份比

DIFF_ROW = ("9 和不分兩份比（同比例／50/50）最大跌幅差、這一波差"
            "（萬元，本方案跌幅減對照跌幅；正＝跌得比較多、負＝跌得比較少）")


def diff_text(r: dict) -> str:
    """drop 是負數；max_drawdown_diff＝drop_本 − drop_對照。換成和第 6 欄同方向（跌幅為正）的萬元：−diff × 100。"""
    a, b = r["Q7"]["same_w"], r["Q7"]["fifty"]
    return (f"{s1(-a['max_drawdown_diff'] * 100)}、{s1(-a['this_wave_diff'] * 100)}／"
            f"{s1(-b['max_drawdown_diff'] * 100)}、{s1(-b['this_wave_diff'] * 100)}")


# ---------------------------------------------------------------- 其他欄（同 r5_walk.user_table，只把數字格式換成不出現 -0.0）

def _dd_text(r: dict, k: str) -> str:
    q4 = r["Q4"]
    parts = [q4.get("long_unit_nav", {}).get(k), q4.get("quant_unit_nav", {}).get(k), q4["account"][k]]
    return "／".join("—" if x is None else f1(x["wan_display"]) for x in parts)


def render_user_table(out: dict) -> str:
    """固定欄位，不依結果增減；不放期末值、Q7 期末差額、任何報酬率。依風險由小到大 A、B、C。"""
    lines = ["| 項目 | 方案 | 主跑 | 逐年 D 版 |", "|---|---|---|---|"]

    def cell(r, fn):
        return "—" if r is None else fn(r)

    for plan in ("A", "B", "C"):
        p = out["plans"].get(plan, {})
        m, y = p.get("main"), p.get("yearly_d")
        if plan == "A":
            lines.append(f"| 6 最大跌幅（帳戶每 100 萬，萬元）全期 | A | {f1(m['Q4']['account']['all']['wan_display'])} | — |")
            lines.append(f"| 6 最大跌幅 這一波 | A | {f1(m['Q4']['account']['this_wave']['wan_display'])} | — |")
            continue
        rows = [
            ("1 量化線 D（萬元）", W._d_text),
            ("2 D 碰到幾次", W._touch_text),
            ("3 全期離 D 最近", closest_text),
            ("4 警戒", W._alert_text),
            ("5 年度轉帳被擋／延後後取消", W._annual_text),
            ("6 最大跌幅（每 100 萬長期／每 100 萬量化／每 100 萬帳戶，萬元，全期）", lambda r: _dd_text(r, "all")),
            ("6 最大跌幅（同上，這一波）", lambda r: _dd_text(r, "this_wave")),
            ("7 量化占比（月底）最小～最大", lambda r: f"{f1(r['Q6']['min'] * 100)}%～{f1(r['Q6']['max'] * 100)}%"),
            ("8 成交筆數／熔斷造成／成本元",
             lambda r: f"{r['Q5']['trades']}／{r['Q5']['breaker_trades']}／{round(r['Q5']['cost_yuan']):,}"),
            (DIFF_ROW, diff_text),
        ]
        for name, fn in rows:
            lines.append(f"| {name} | {plan} | {cell(m, fn)} | {cell(y, fn)} |")
    lines.append("")
    lines.append("附文：" + out["fixed_text"]["q1_main"])
    lines.append("附文：" + out["fixed_text"]["yearly_bound"])
    for k in ("1", "2", "3", "5"):
        lines.append(f"限制 {k}：" + out["limits"][k])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 產檔

def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def build(source: Path = SOURCE_PATH, sha_path: Path = SOURCE_SHA_PATH) -> dict:
    raw = source.read_bytes()
    sha = sha256_bytes(raw)
    recorded = sha_path.read_text(encoding="utf-8").strip()
    if sha != recorded:
        raise RenderError("主檔 sha256 和 .sha256 檔不符，不產表")
    out = json.loads(raw.decode("utf-8"))
    return {"source": source.name, "source_sha256": sha, "registration_sha": out["registration_sha"],
            "renderer": "twswing.research.r5_user_table.render_user_table",
            "supersedes": "results/r5_b_replay.json 的 user_table 欄位（保留不改）",
            "note": REASON, "user_table": render_user_table(out)}


def dump(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="第五輪 B 使用者表：只讀 r5_b_replay.json，另存 r5_b_user_table.json")
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    args = ap.parse_args(argv)
    doc = build()
    args.out.write_text(dump(doc), encoding="utf-8")
    print(f"寫好 {args.out.name}；來源 sha256 {doc['source_sha256']}")
    print(sha256_bytes(args.out.read_bytes()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
