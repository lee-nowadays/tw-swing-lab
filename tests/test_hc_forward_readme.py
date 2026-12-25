"""README 寫的新高突破期限和 config/forward_windows.json 一樣。"""

from twswing import forwardsite as fw


def test_readme_deadline_matches_config():
    readme = (fw.ROOT / "README.md").read_text(encoding="utf-8")
    w = fw.windows(fw.load())["breakout"]
    line = next(l for l in readme.splitlines() if "新高突破（模擬實驗" in l)
    assert f"{w['months']} 個月" in line and w["until"] in line
