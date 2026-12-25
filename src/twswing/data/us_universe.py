"""美股要看哪些股票：標普 500＋那斯達克 100 的成分股、常用 ETF、台灣公司的 ADR。

成分股名單每次更新時從維基百科的成分股表抓（公開、免費）；抓不到或看起來不對，就用上次存的，
再不行用 data/us_universe.csv。名單只決定「看哪些」，不是推薦。
"""

from __future__ import annotations

import csv
import re
from html.parser import HTMLParser
from pathlib import Path

CSV_PATH = Path(__file__).resolve().parents[3] / "data" / "us_universe.csv"
WIKI = {"sp": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
        "nd": "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"}
FIELDS = ("id", "en", "ind", "sp", "nd")

# GICS 11 大類（標普的表）；那斯達克 100 那張表有時用 ICB 的分類，名字不同的放在後面
SECTORS = {
    "Information Technology": "資訊科技", "Financials": "金融", "Health Care": "醫療保健",
    "Consumer Discretionary": "非必需消費", "Communication Services": "通訊服務", "Industrials": "工業",
    "Consumer Staples": "必需消費", "Energy": "能源", "Utilities": "公用事業", "Real Estate": "房地產",
    "Materials": "原物料",
}
ICB = {"Technology": "資訊科技", "Telecommunications": "通訊服務", "Basic Materials": "原物料"}
SECTOR_ETF = {"資訊科技": "XLK", "金融": "XLF", "醫療保健": "XLV", "非必需消費": "XLY", "通訊服務": "XLC", "工業": "XLI",
              "必需消費": "XLP", "能源": "XLE", "公用事業": "XLU", "房地產": "XLRE", "原物料": "XLB"}

# ETF：代號 → (中文名, 分類, 每天幾倍)。倍數是發行商寫的每日目標
ETFS = {
    "SPY": ("標普 500", "大盤", 1), "VOO": ("標普 500（Vanguard）", "大盤", 1), "QQQ": ("那斯達克 100", "大盤", 1),
    "DIA": ("道瓊 30", "大盤", 1), "IWM": ("羅素 2000 小型股", "大盤", 1), "RSP": ("標普 500 等權重", "大盤", 1),
    "VTI": ("全美股票", "大盤", 1),
    "XLK": ("科技類股", "類股", 1), "XLF": ("金融類股", "類股", 1), "XLV": ("醫療類股", "類股", 1),
    "XLY": ("非必需消費類股", "類股", 1), "XLC": ("通訊類股", "類股", 1), "XLI": ("工業類股", "類股", 1),
    "XLP": ("必需消費類股", "類股", 1), "XLE": ("能源類股", "類股", 1), "XLU": ("公用事業類股", "類股", 1),
    "XLRE": ("房地產類股", "類股", 1), "XLB": ("原物料類股", "類股", 1),
    "SMH": ("半導體（VanEck）", "主題", 1), "SOXX": ("半導體（iShares）", "主題", 1), "IGV": ("軟體", "主題", 1),
    "XBI": ("生技", "主題", 1), "ARKK": ("ARK 創新", "主題", 1), "ITA": ("航太國防", "主題", 1),
    "SCHD": ("高股息（Schwab）", "股息", 1), "VYM": ("高股息（Vanguard）", "股息", 1),
    "VT": ("全球股票", "海外", 1), "VEA": ("美國以外已開發市場", "海外", 1), "VWO": ("新興市場", "海外", 1),
    "EWT": ("台灣", "海外", 1), "EWJ": ("日本", "海外", 1), "FXI": ("中國大型股", "海外", 1),
    "SHY": ("1–3 年美國公債", "債券", 1), "IEF": ("7–10 年美國公債", "債券", 1), "TLT": ("20 年以上美國公債", "債券", 1),
    "BND": ("美國整體債券", "債券", 1), "LQD": ("投資級公司債", "債券", 1), "HYG": ("高收益債", "債券", 1),
    "GLD": ("黃金", "商品", 1), "SLV": ("白銀", "商品", 1), "USO": ("原油期貨", "商品", 1),
    "IBIT": ("比特幣（iShares）", "商品", 1),
    "QLD": ("那斯達克 100 兩倍", "槓桿", 2), "TQQQ": ("那斯達克 100 三倍", "槓桿", 3), "SSO": ("標普 500 兩倍", "槓桿", 2),
    "UPRO": ("標普 500 三倍", "槓桿", 3), "SOXL": ("半導體三倍", "槓桿", 3), "SQQQ": ("那斯達克 100 反向三倍", "槓桿", -3),
}
# 台灣公司的 ADR：代號 → (名字, 台股代號, 一張 ADR 等於幾股台股)
ADRS = {"TSM": ("台積電 ADR", "2330", 5), "UMC": ("聯電 ADR", "2303", 5), "ASX": ("日月光投控 ADR", "3711", 2),
        "CHT": ("中華電 ADR", "2412", 10)}
# 指數、匯率：只畫圖和寫數字，不進選股表
INDEXES = {"^GSPC": "標普 500", "^IXIC": "那斯達克", "^DJI": "道瓊", "^SOX": "費城半導體", "^VIX": "VIX", "TWD=X": "美元兌台幣"}

# 常見公司的中文名；沒列的顯示英文名
ZH = {
    "AAPL": "蘋果", "MSFT": "微軟", "NVDA": "輝達", "GOOGL": "Alphabet A", "GOOG": "Alphabet C", "AMZN": "亞馬遜", "META": "Meta",
    "TSLA": "特斯拉", "AVGO": "博通", "AMD": "超微", "INTC": "英特爾", "QCOM": "高通", "MU": "美光", "TXN": "德州儀器",
    "AMAT": "應用材料", "LRCX": "科林研發", "KLAC": "科磊", "ASML": "艾司摩爾", "ARM": "安謀", "MRVL": "邁威爾", "ADI": "亞德諾",
    "NXPI": "恩智浦", "SMCI": "美超微", "DELL": "戴爾", "HPQ": "惠普", "IBM": "IBM", "ORCL": "甲骨文", "CRM": "賽富時",
    "ADBE": "奧多比", "CSCO": "思科", "NFLX": "網飛", "DIS": "迪士尼", "PLTR": "Palantir", "UBER": "優步", "ABNB": "愛彼迎",
    "BRK-B": "波克夏 B", "JPM": "摩根大通", "BAC": "美國銀行", "WFC": "富國銀行", "C": "花旗", "GS": "高盛", "MS": "摩根士丹利",
    "V": "Visa", "MA": "萬事達", "AXP": "美國運通", "PYPL": "PayPal", "BLK": "貝萊德", "LLY": "禮來", "JNJ": "嬌生",
    "PFE": "輝瑞", "MRK": "默克", "ABBV": "艾伯維", "UNH": "聯合健康", "AMGN": "安進", "MRNA": "莫德納", "WMT": "沃爾瑪",
    "COST": "好市多", "HD": "家得寶", "LOW": "勞氏", "TGT": "目標百貨", "MCD": "麥當勞", "SBUX": "星巴克", "NKE": "耐吉",
    "KO": "可口可樂", "PEP": "百事", "PG": "寶僑", "PM": "菲利普莫里斯", "XOM": "埃克森美孚", "CVX": "雪佛龍", "BA": "波音",
    "CAT": "開拓重工", "GE": "奇異航太", "HON": "漢威", "LMT": "洛克希德馬丁", "RTX": "雷神技術", "UPS": "優比速", "FDX": "聯邦快遞",
    "F": "福特", "GM": "通用汽車", "T": "AT&T", "VZ": "威訊", "TMUS": "T-Mobile", "INTU": "Intuit", "PDD": "拼多多",
    "DE": "迪爾", "MMM": "3M", "DAL": "達美航空", "UAL": "聯合航空", "MAR": "萬豪", "HLT": "希爾頓", "BKNG": "Booking",
}


class _Tables(HTMLParser):
    """網頁裡每一張最外層的表：每一列的文字（標題也算一列），註解的小字不要。"""

    def __init__(self):
        super().__init__()
        self.depth, self.tables, self.cell, self.skip = 0, [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.tables.append([])
        elif not self.depth:
            return
        elif tag == "tr":
            self.tables[-1].append([])
        elif tag in ("td", "th") and self.tables[-1]:
            self.cell = []
        elif tag in ("sup", "style"):
            self.skip += 1

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag in ("td", "th") and self.cell is not None:
            self.tables[-1][-1].append(re.sub(r"\s+", " ", "".join(self.cell)).strip())
            self.cell = None
        elif tag in ("sup", "style") and self.skip:
            self.skip -= 1
        elif tag == "table":
            self.depth -= 1

    def handle_data(self, data):
        if self.cell is not None and not self.skip:
            self.cell.append(data)


def parse_table(html: str) -> list[dict]:
    """成分股表 → [{ id, en, ind }]。有代號、公司、產業三欄的表裡取最長的那張（同一頁還有歷年異動的表）；
    欄位用標題找，不看第幾欄、也不看表的 id（維基常常改）。"""
    p = _Tables()
    p.feed(html)
    return max((_rows([x for x in t if x]) for t in p.tables), key=len, default=[])


def _rows(rows: list[list[str]]) -> list[dict]:
    if not rows:
        return []
    head = [h.lower() for h in rows[0]]

    def col(*words):
        return next((i for w in words for i, h in enumerate(head) if w in h), None)

    sid, name, ind = col("ticker", "symbol"), col("company", "security"), col("gics sector", "icb industry")  # 不找單獨的 sector：「ICB Subsector」是更細的分類
    if None in (sid, name, ind):
        return []
    out = {}
    for r in rows[1:]:
        if len(r) <= max(sid, name, ind):
            continue
        t = r[sid].upper().replace(".", "-")
        if re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", t):
            out[t] = {"id": t, "en": r[name], "ind": SECTORS.get(r[ind]) or ICB.get(r[ind]) or "未分類"}
    return list(out.values())


def merge(sp: list[dict], nd: list[dict]) -> list[dict]:
    """兩張表合起來；兩邊都有的用標普那張的產業。"""
    nds = {x["id"] for x in nd}
    out = [{**x, "sp": True, "nd": x["id"] in nds} for x in sp]
    have = {x["id"] for x in sp}
    return out + [{**x, "sp": False, "nd": True} for x in nd if x["id"] not in have]


def sane(rows: list[dict], before: list[dict]) -> bool:
    """看起來像不像真的名單：檔數、產業、和上次的重疊。不像就不用（維基誰都能改）。"""
    sp, nd = {x["id"] for x in rows if x["sp"]}, {x["id"] for x in rows if x["nd"]}
    if not (495 <= len(sp) <= 510 and 95 <= len(nd) <= 110):
        return False
    if len({x["ind"] for x in rows if x["sp"]} - {"未分類"}) != len(SECTORS):
        return False
    if sum(x["ind"] == "未分類" for x in rows) > 10:
        return False
    # 那斯達克 100 每年 12 月會一次換掉好幾檔，門檻放鬆一點，不然名單會永遠停在舊的
    for key, now, keep in (("sp", sp, 0.93), ("nd", nd, 0.85)):
        was = {x["id"] for x in before if x[key]}
        if was and len(was & now) < keep * len(was):
            return False
    ind = {x["id"]: x["ind"] for x in before}
    return sum(x["id"] in ind and ind[x["id"]] != x["ind"] for x in rows) <= 15  # 一次改很多檔的類股，多半是有人亂改


def read_csv(path: Path = CSV_PATH) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [{**r, "sp": r["sp"] == "1", "nd": r["nd"] == "1"}
                for r in csv.DictReader(x for x in f if not x.startswith("#"))]


def fetch(get, before: list[dict]) -> tuple[list[dict], str]:
    """get(url) → 網頁文字。回傳（名單, 說明）；抓不到或不像就回上次的名單和原因。"""
    try:
        rows = merge(parse_table(get(WIKI["sp"])), parse_table(get(WIKI["nd"])))
    except Exception as exc:  # noqa: BLE001
        return before, f"成分股名單沒抓到（{type(exc).__name__}），用上次的"
    if not sane(rows, before):
        return before, "成分股名單看起來不對，用上次的"
    return rows, ""


def display_name(sid: str, en: str = "") -> str:
    if sid in ETFS:
        return ETFS[sid][0]
    if sid in ADRS:
        return ADRS[sid][0]
    return ZH.get(sid) or en
