import json

import pytest

from twswing.discord import COLOR_BUY, COLOR_REMINDER, check_limits, webhook_url
from twswing.research import load_note


def write(tmp_path, note):
    path = tmp_path / "note.json"
    path.write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
    return path


def test_note_becomes_discord_cards(tmp_path):
    text, embeds = load_note(write(tmp_path, {
        "text": "研究｜D6",
        "cards": [{"title": "🚀 D6", "description": "說明", "color": "good",
                   "fields": [{"name": "數字", "value": "22.8%", "inline": True}], "footer": "註"},
                  {"title": "第二張"}],
    }))
    assert text == "研究｜D6"
    assert embeds[0]["color"] == COLOR_BUY and embeds[0]["fields"][0]["inline"] is True
    assert embeds[0]["footer"] == {"text": "註"}
    assert embeds[1]["color"] == COLOR_REMINDER and "footer" not in embeds[1]


def test_too_long_note_is_rejected_before_sending(tmp_path):
    with pytest.raises(ValueError, match="欄位"):
        load_note(write(tmp_path, {"cards": [{"title": "t", "fields": [{"name": "n", "value": "x" * 1100}]}]}))
    with pytest.raises(ValueError, match="整則訊息"):
        check_limits([{"title": "t", "description": "x" * 4000}, {"title": "t", "description": "x" * 4000}])


def test_webhook_names(monkeypatch):
    for name in ("DISCORD_INVESTOR_WEBHOOK_URL", "DISCORD_RESEARCH_WEBHOOK_URL", "DISCORD_WEBHOOK_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://old")
    assert webhook_url("DISCORD_INVESTOR_WEBHOOK_URL") == "https://old"  # 改名前的 .env 仍可用
    with pytest.raises(SystemExit):
        webhook_url("DISCORD_RESEARCH_WEBHOOK_URL")  # 研究頻道不會誤送到投資頻道
    monkeypatch.setenv("DISCORD_RESEARCH_WEBHOOK_URL", "https://research")
    assert webhook_url("DISCORD_RESEARCH_WEBHOOK_URL") == "https://research"
