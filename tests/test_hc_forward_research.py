"""「研究中」不列已經有結論、結論是移除的研究。"""

import json

from twswing import siteinfo

ARCHIVE = siteinfo.ROOT / "archive" / "research-2026-12" / "results"


def test_removed_research_not_listed_as_ongoing():
    s4 = json.loads((ARCHIVE / "r3_s4.json").read_text(encoding="utf-8"))["strategies"]["S4"]["verdict"]["status"]
    u1 = json.loads((ARCHIVE / "r4_u1.json").read_text(encoding="utf-8"))["evaluation"]["status"]
    assert "移除" in s4 and "移除" in u1  # 封存的結論
    assert not {"s4", "u1"} & set(siteinfo.RESEARCH)
    assert siteinfo.research_rows("us") == siteinfo.research_rows("tw") == []
