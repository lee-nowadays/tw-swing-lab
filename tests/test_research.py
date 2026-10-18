import json

import pytest

from twswing.discord import COLOR_BUY, COLOR_REMINDER, check_limits, webhook_url
from twswing.research import load_note, render_table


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


def test_table_aligns_numbers_even_with_chinese_labels():
    text = render_table(["", "2015-21", "2022-26"], [["D6", "+23%", "+32%"], ["一半0050", "-5%", "+100%"]])
    lines = text.strip("`\n").splitlines()
    assert lines[0] == "          2015-21  2022-26"
    assert lines[1] == "D6           +23%     +32%"
    assert lines[2] == "一半0050      -5%    +100%"  # 中文字佔兩格


def test_table_field_in_note(tmp_path):
    _, embeds = load_note(write(tmp_path, {"cards": [{"title": "t", "fields": [
        {"name": "每年平均報酬", "table": {"columns": ["", "A"], "rows": [["D6", "+23%"]]}}]}]}))
    assert embeds[0]["fields"][0]["value"].startswith("```") and "+23%" in embeds[0]["fields"][0]["value"]


def test_table_without_header_puts_names_last():
    text = render_table(["", "", ""], [["+1.2%", "+1.2%", "正二分批"], ["-0.3%", "+10.5%", "0050 一直抱"]])
    assert text.strip("`\n").splitlines() == ["+1.2%   +1.2%  正二分批", "-0.3%  +10.5%  0050 一直抱"]
