"""1 月重新驗證用：兩份 results/backtest.json（凍結的 vs 新資料重跑的）並排比較，輸出 Markdown。

    python scripts/compare_backtest.py 舊.json 新.json

每個組合（ETF 新買點、核心加衛星…）和 0050 基準，比全期、樣本外的年化報酬、最大跌幅、夏普；
再列設定檔（ETF 規則、保留的型態、持股上限…）有沒有變。最後一行是結論：
- 「站得住」：正式在用的組合（status live）**樣本外（2022 年以後）**夏普不低於一直拿 0050，而且設定沒變。
- 否則寫出是哪一條沒過，交給人看。
只看樣本外（12/23 審查）：全期裡 2015～2021 是當初挑規則的年份，拿來判斷幾乎一定過。
"""

from __future__ import annotations

import json
import sys

METRICS = (("cagr", "年化", "pct"), ("max_drawdown", "最大跌幅", "pct"), ("sharpe", "夏普", "num"))
PERIODS = (("all", "全期"), ("out_of_sample", "樣本外"))
CONFIG_KEYS = ("etf_rule", "kept", "max_positions", "core_weight", "stocks_follow_light", "universe_top_n", "stop_mode",
               "rebalance")


def _fmt(v, kind: str) -> str:
    if v is None:
        return "—"
    return f"{v * 100:.1f}%" if kind == "pct" else f"{v:.2f}"


def _rows(d: dict) -> dict[str, dict]:
    return {p["id"]: p for p in d.get("portfolios", [])}


def _engine(d: dict) -> str:
    fx = d.get("engine_fixes") or {"": False}  # 12 月凍結的那份還沒有這一欄，是修正前
    return "修正後" if all(fx.values()) else "修正前"


def compare(old: dict, new: dict) -> tuple[str, bool]:
    lines = [f"### 回測重新驗證：資料 {old.get('data_through')} → {new.get('data_through')}", ""]
    o, n = _rows(old), _rows(new)
    lines.append("| 組合 | 期間 | " + " | ".join(f"{label}（舊→新）" for _, label, _ in METRICS) + " |")
    lines.append("|---|---|" + "---|" * len(METRICS))
    for pid, p in n.items():
        for key, plabel in PERIODS:
            a, b = (o.get(pid) or {}).get(key) or {}, p.get(key) or {}
            if not b:
                continue
            cells = [f"{_fmt(a.get(m), k)} → {_fmt(b.get(m), k)}" for m, _, k in METRICS]
            lines.append(f"| {p.get('name', pid)} | {plabel} | " + " | ".join(cells) + " |")
    changed = [k for k in CONFIG_KEYS if (old.get("config") or {}).get(k) != (new.get("config") or {}).get(k)]
    a, b = _engine(old), _engine(new)
    lines += ["", f"算法：{a} → {b}" + ("。個股的組合新舊差別有一部分是換算法造成的，不全是新資料；ETF 換檔規則和 0050 不該跟著算法變，變了要查"
                                       if a != b else "")]
    lines += ["", "設定有變：" + ("、".join(changed) if changed else "沒有")]
    bench = ((n.get("hold_0050") or {}).get("out_of_sample") or {}).get("sharpe")
    problems = list(f"設定 {k} 變了" for k in changed)
    for p in n.values():
        if p.get("status") != "live":
            continue
        s = (p.get("out_of_sample") or {}).get("sharpe")
        if s is None or bench is None or s < bench:
            problems.append(f"{p.get('name')} 樣本外夏普 {_fmt(s, 'num')} 低於一直拿 0050 的 {_fmt(bench, 'num')}")
    ok = not problems
    lines += ["", "結論：站得住（正式在用的組合樣本外夏普不低於 0050，設定沒變）" if ok else "結論：要人看：" + "；".join(problems)]
    return "\n".join(lines), ok


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 2:
        print(__doc__)
        return 2
    old, new = (json.load(open(p, encoding="utf-8")) for p in argv)
    text, _ok = compare(old, new)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
