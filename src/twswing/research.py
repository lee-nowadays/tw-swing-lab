"""研究結論推到 Discord 研究頻道。

研究結論寫成 research/<日期>-<主題>.json，推上 GitHub 後由 .github/workflows/research.yml 自動推送新增的檔案：

    python -m twswing.research research/2026-10-17-d6.json            # 檢查格式並印出內容
    python -m twswing.research research/2026-10-17-d6.json --notify   # 推送（需要 DISCORD_RESEARCH_WEBHOOK_URL）

檔案格式：
    {"text": "手機推播顯示的一行",
     "cards": [{"title": "...", "description": "...", "color": "good|bad|info|warning|neutral",
                "fields": [{"name": "...", "value": "..."},
                           {"name": "...", "table": {"columns": ["", "2015-21", "2022-26"],
                                                     "rows": [["D6", "+23%", "+32%"]]}}],
                "footer": "..."}]}

寫法（使用者在手機上看）：
- 標題就是結論，開頭用 ✅／❌。說明最多兩行，講規則和接下來怎麼做
- 數字放進 table（等寬字型對齊），報酬和「最慘時跌多少」分成兩張表，取整數
- 一張卡最多 3～4 個欄位、每欄最多 3 行；不用「報酬÷回撤」「樣本內」這類術語
"""

from __future__ import annotations

import argparse
import json
import unicodedata
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

from twswing.discord import (
    COLOR_BUY, COLOR_IDLE, COLOR_REMINDER, COLOR_SELL, COLOR_WARNING, RESEARCH_WEBHOOK, check_limits, post_discord,
    webhook_url,
)

COLORS = {"good": COLOR_BUY, "bad": COLOR_SELL, "neutral": COLOR_IDLE, "info": COLOR_REMINDER, "warning": COLOR_WARNING}


def display_width(text: str) -> int:
    """中文字在等寬字型裡佔兩格。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def render_table(columns: list[str], rows: list[list[str]]) -> str:
    """Discord 的程式碼區塊是等寬字型，用來對齊數字。第一欄靠左，其餘靠右。"""
    table = [[str(c) for c in columns]] + [[str(c) for c in r] for r in rows]
    widths = [max(display_width(r[k]) for r in table) for k in range(len(columns))]
    lines = []
    for r in table:
        cells = [r[0] + " " * (widths[0] - display_width(r[0]))]
        cells += [" " * (widths[k] - display_width(r[k])) + r[k] for k in range(1, len(columns))]
        lines.append("  ".join(cells).rstrip())
    return "```\n" + "\n".join(lines) + "\n```"


def field_value(f: dict) -> str:
    return render_table(f["table"]["columns"], f["table"]["rows"]) if "table" in f else f["value"]


def to_embed(card: dict) -> dict:
    embed = {
        "title": card["title"],
        "description": card.get("description", ""),
        "color": COLORS[card.get("color", "info")],
        "fields": [{"name": f["name"], "value": field_value(f), "inline": f.get("inline", False)}
                   for f in card.get("fields", [])],
    }
    if card.get("footer"):
        embed["footer"] = {"text": card["footer"]}
    return embed


def load_note(path: Path) -> tuple[str, list[dict]]:
    """回傳（推播文字、卡片）；格式或長度不對時直接報錯，不會送出一半。"""
    note = json.loads(path.read_text(encoding="utf-8"))
    embeds = [to_embed(c) for c in note["cards"]]
    check_limits(embeds)
    return note.get("text") or embeds[0]["title"], embeds


def format_note(text: str, embeds: list[dict]) -> str:
    lines = [text]
    for e in embeds:
        lines += ["", e["title"], e["description"]]
        lines += [f"[{f['name']}]\n{f['value']}" for f in e["fields"]]
        if e.get("footer"):
            lines.append(f"（{e['footer']['text']}）")
    return "\n".join(lines).replace("**", "")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="把研究結論推到 Discord 研究頻道")
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--notify", action="store_true", help="推送到 Discord")
    args = parser.parse_args(argv)

    load_dotenv(find_dotenv(usecwd=True))
    notes = [load_note(Path(p)) for p in args.paths]  # 全部檢查過才開始送
    for text, embeds in notes:
        print(format_note(text, embeds), end="\n\n")
        if args.notify:
            post_discord(webhook_url(RESEARCH_WEBHOOK), text, embeds)


if __name__ == "__main__":
    main()
