"""12/24 晚上：網站看得到的組合名字和說明不再有舊名字。"""

from twswing.sim.portfolios import portfolio_defs
from twswing.sitenames import DISPLAY_NAMES


def test_no_old_names_on_site():
    texts = [*DISPLAY_NAMES.values(), *(t for d in portfolio_defs() for t in (d.name, d.description))]
    assert not [t for t in texts if any(o in t for o in ("ETF 新買點", "正二"))]
    assert not [t for t in DISPLAY_NAMES.values() if any(o in t for o in ("一直拿", "換檔", "一直抱", "切換規則", "七成照"))]  # 1/2 用詞：長期持有、轉換策略
