"""研究結論推到 Discord 研究頻道。

研究結論寫成 research/<日期>-<主題>.json，推上 GitHub 後由 .github/workflows/research.yml 自動推送新增的檔案：

    python -m twswing.research research/2026-10-17-d6.json            # 檢查格式並印出內容
    python -m twswing.research research/2026-10-17-d6.json --notify   # 推送（需要 DISCORD_RESEARCH_WEBHOOK_URL）

檔案格式：
    {"text": "手機推播顯示的一行",
     "cards": [{"title": "...", "description": "...", "color": "good|bad|info|warning|neutral",
                "fields": [{"name": "...", "value": "...", "inline": false}], "footer": "..."}]}
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

from twswing.discord import (
    COLOR_BUY, COLOR_IDLE, COLOR_REMINDER, COLOR_SELL, COLOR_WARNING, RESEARCH_WEBHOOK, check_limits, post_discord,
    webhook_url,
)

COLORS = {"good": COLOR_BUY, "bad": COLOR_SELL, "neutral": COLOR_IDLE, "info": COLOR_REMINDER, "warning": COLOR_WARNING}


def to_embed(card: dict) -> dict:
    embed = {
        "title": card["title"],
        "description": card.get("description", ""),
        "color": COLORS[card.get("color", "info")],
        "fields": [{"name": f["name"], "value": f["value"], "inline": f.get("inline", False)}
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
