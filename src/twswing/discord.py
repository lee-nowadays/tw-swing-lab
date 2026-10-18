"""Discord webhook：兩個頻道各用一個 webhook。

- 投資頻道（DISCORD_INVESTOR_WEBHOOK_URL）：每日訊號、盤前卡片、週報
- 研究頻道（DISCORD_RESEARCH_WEBHOOK_URL）：回測與研究結論

網址只放在 .env（本機）與 GitHub Secrets，不 commit。
"""

from __future__ import annotations

import os
import unicodedata

import requests

INVESTOR_WEBHOOK = "DISCORD_INVESTOR_WEBHOOK_URL"
RESEARCH_WEBHOOK = "DISCORD_RESEARCH_WEBHOOK_URL"
LEGACY_WEBHOOK = "DISCORD_WEBHOOK_URL"  # 2026-10-17 改名前的投資頻道

# 卡片左側色條。顏色只是輔助，重點一定同時寫在標題的圖示與文字裡
COLOR_BUY = 0x0CA30C
COLOR_SELL = 0xD03B3B
COLOR_IDLE = 0x898781
COLOR_REMINDER = 0x2A78D6
COLOR_WARNING = 0xFAB219

# Discord 限制
MAX_EMBEDS, MAX_TOTAL = 10, 6000
MAX_TITLE, MAX_DESCRIPTION, MAX_FIELDS, MAX_FIELD_NAME, MAX_FIELD_VALUE, MAX_FOOTER = 256, 4096, 25, 256, 1024, 2048


def webhook_url(env: str) -> str:
    url = os.environ.get(env) or (os.environ.get(LEGACY_WEBHOOK) if env == INVESTOR_WEBHOOK else None)
    if not url:
        raise SystemExit(f"沒有設定 {env}：本機放在 .env，GitHub Actions 放在 Secrets。")
    return url


def check_limits(embeds: list[dict]) -> None:
    """超過 Discord 限制時整則訊息會被拒絕，送出前先檢查。"""
    if len(embeds) > MAX_EMBEDS:
        raise ValueError(f"一則訊息最多 {MAX_EMBEDS} 張卡片，現在 {len(embeds)} 張")
    total = 0
    for e in embeds:
        fields = e.get("fields", [])
        checks = [("標題", e.get("title", ""), MAX_TITLE), ("說明", e.get("description", ""), MAX_DESCRIPTION),
                  ("頁尾", e.get("footer", {}).get("text", ""), MAX_FOOTER)]
        checks += [(f"欄位名稱「{f['name']}」", f["name"], MAX_FIELD_NAME) for f in fields]
        checks += [(f"欄位「{f['name']}」", f["value"], MAX_FIELD_VALUE) for f in fields]
        for label, text, limit in checks:
            if len(text) > limit:
                raise ValueError(f"{label} 有 {len(text)} 字，超過 {limit}")
        if len(fields) > MAX_FIELDS:
            raise ValueError(f"「{e.get('title')}」有 {len(fields)} 個欄位，超過 {MAX_FIELDS}")
        total += sum(len(text) for _, text, _ in checks)
    if total > MAX_TOTAL:
        raise ValueError(f"整則訊息 {total} 字，超過 {MAX_TOTAL}")


def post_discord(webhook: str, text: str, embeds: list[dict] | None = None) -> None:
    payload = {"content": text[:1990]}
    if embeds:
        check_limits(embeds)
        payload["embeds"] = embeds
    resp = requests.post(webhook, json=payload, timeout=30)
    resp.raise_for_status()


def display_width(text: str) -> int:
    """中文字在等寬字型裡佔兩格。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def code_table(rows: list[list[str]], align: str) -> str:
    """Discord 程式碼區塊是等寬字型，用來對齊數字。align 每欄一個字：l 靠左、r 靠右。

    中文名稱放在最後一欄靠左：手機字型裡中文字寬不一定剛好兩格，放最後就不會讓後面的欄位跑掉。
    """
    rows = [[str(c) for c in r] for r in rows]
    widths = [max(display_width(r[k]) for r in rows) for k in range(len(align))]
    lines = []
    for r in rows:
        cells = [c + " " * (w - display_width(c)) if a == "l" else " " * (w - display_width(c)) + c
                 for c, w, a in zip(r, widths, align)]
        lines.append("  ".join(cells).rstrip())
    return "```\n" + "\n".join(lines) + "\n```"


def embed_text(embed: dict) -> str:
    """卡片的純文字版，給終端機與 GitHub Actions 的紀錄看。"""
    lines = [embed["title"], embed.get("description", "")]
    for f in embed.get("fields", []):
        lines += [f"[{f['name']}]", f["value"].replace("```", "").strip("\n")]
    if embed.get("footer"):
        lines.append(f"（{embed['footer']['text']}）")
    return "\n".join(line for line in lines if line).replace("**", "")
