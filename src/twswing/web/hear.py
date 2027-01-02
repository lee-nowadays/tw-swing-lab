"""把你在網站上講的（或打的）一句話，變成 voice.py 看得懂的一項一項（使用者 12/28：在自己的網站直接用語音記）。

- 只用固定規則，不叫 AI、不花錢，也不連網路：同一句話每次結果都一樣。
- 不猜：每一個數字都要有地方放；少了、多了、有兩種可能、像在問問題或還沒發生的，都不記，說清楚是哪裡（Unclear）。
- 做法：先把句子切成一小塊一小塊（股票、銀行、數字、日期、動作），再把所有切法都試一遍，
  剛好只有一種說得通才算聽懂（手機的語音輸入常常沒有逗號，不能靠標點切）。
- 這裡只管聽懂，不碰資料庫。哪一檔、哪一家對不對、會變成多少，都是 voice.py 原本那套在算。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import product

MAX = 10  # 一次最多幾項，和 voice.PrepareIn 一樣


class Unclear(ValueError):
    """沒聽懂。說的話就是要給他看的。"""


@dataclass
class World:
    """網站現在有的東西，用來認名字。"""
    today: date
    names: dict[str, str] = field(default_factory=dict)  # 股票名字 → 代號
    codes: set[str] = field(default_factory=set)
    held: dict[str, int] = field(default_factory=dict)  # 代號 → 股數
    banks: list[str] = field(default_factory=list)  # 資產頁上的每一家
    lists: list[str] = field(default_factory=list)  # 自選股每一組的名字


@dataclass
class Tok:
    kind: str
    val: object
    raw: str
    at: int
    end: int
    role: str = ""  # 數字前面有說是什麼的：price、total、monthly、rate、left
    ccy: str | None = None
    pause: str = ""  # 前面停頓過：comma 逗號、and 說了「然後、又、還有」、stop 句號


# ---------- 先整理字 ----------

SIMPLE = str.maketrans("买卖张块银现贷万亿价领剩点两个从进转帐账证礼减单单发还钱笔这无国华兴丰联台积电飞达汇", "買賣張塊銀現貸萬億價領剩點兩個從進轉帳帳證禮減單單發還錢筆這無國華興豐聯台積電飛達匯")
DIGITS = "零〇一二兩三四五六七八九"
CN = {**{c: i for i, c in enumerate("零一二三四五六七八九")}, "〇": 0, "兩": 2}
UNIT = {"十": 10, "百": 100, "千": 1000, "萬": 10_000, "億": 100_000_000}
NUMCH = "0-9零〇一二兩三四五六七八九十百千萬億"
# 語音輸入常寫成同音字的：只換「放在這裡只可能是那個意思」的，買賣這種會變成相反意思的不換
SOUND = [
    (rf"(?<=[{NUMCH}半])\s*[古鼓谷骨](?![{NUMCH}]*[A-Z])", "股"), (rf"(?<=[{NUMCH}])\s*章", "張"), (rf"(?<=[{NUMCH}])\s*[快筷]", "塊"),
    ("軍價|君價|均架", "均價"), ("成交架", "成交價"), ("配習|賠息|配西", "配息"), ("心貸|信帶|新貸|信代", "信貸"), ("獻金", "現金"), ("停孫|停筍|停榫", "停損"),
    ("[釦]", "扣"), ("周(?=[一二三四五六日天末])", "週"), ("(?<=[上下這本])(個?)周", r"\1週"),
    (rf"(?<![{NUMCH}])[零〇O0]{{2}}\s*(?:五零|五十|50)(?!\d)", "0050"), ("(?:元大)?台灣(?:五十|五零)", "台灣50"), ("元大(?:五十|五零|50)", "台灣50"), ("富邦台(?:五十|五零)", "富邦台50"),
    ("[卷劵圈]商", "券商"), ("買近", "買進"), ("賣初", "賣出"), ("覆原|復元|復園", "復原"), ("正[貳兩]", "正二"), ("字選", "自選"),
]


def tidy(text: str) -> str:
    s = text.replace("，", " ， ")  # 全形逗號一定是停頓；半形的可能是千分位（1,200）
    s = unicodedata.normalize("NFKC", s).upper().replace("臺", "台").translate(SIMPLE)
    s = re.sub(r"(?<![\d.,])([1-9]\d{0,2}(?:,\d{3})+)(?![\d,])", lambda m: m[1].replace(",", ""), s)
    s = re.sub(r"(?<![A-Z])((?:[A-Z]\s+){1,4}[A-Z])(?![A-Z])", lambda m: re.sub(r"\s", "", m[1]), s)  # T Q Q Q
    s = re.sub(r"(?<![\dA-Z])(\d{5})\s+([A-Z])(?![A-Z])", r"\1\2", s)  # 00631 L
    s = re.sub(r"(?<![\dA-Z])O{2}(?=\d{2,4})", "00", s)  # OO50
    for bad, good in SOUND:
        s = re.sub(bad, good, s)
    s = re.sub(rf"從\s*[{NUMCH}.點]+\s*(?:塊錢|塊|元|%|趴|股|張)?\s*(?=改成|改為|變成|調成|[降升調]到|[降升]為)", "", s)  # 利率從 2.5 改成 2.3：只看改成多少
    s = re.sub(r"(?:賣掉了|賣掉|賣出|賣了|賣)\s*全部(?![存進匯轉領])", "全部賣掉", s)
    return re.sub(r"\s+", " ", s).strip()


# ---------- 數字 ----------

def cn_value(r: str) -> float | None:
    """一千兩百、兩萬五、8千9、一零五、十五點二、1.5萬、一點五萬 → 數字。不像一個數字的回 None。"""
    if not r:
        return None
    if m := re.fullmatch(rf"([^點]+點[\d{DIGITS}]+)([千萬億])", r):
        x = cn_value(m[1])
        return None if x is None else round(x * UNIT[m[2]], 6)
    if "點" in r:
        a, _, b = r.partition("點")
        whole = cn_value(a)
        if whole is None or not b or not re.fullmatch(rf"[\d{DIGITS}]+", b) or a[-1] in "百千萬億" and len(a) > 1 and a[-1] != "十":
            return None
        return float(f"{int(whole)}.{''.join(str(CN.get(c, c)) for c in b)}") if whole == int(whole) else None
    parts = re.findall(rf"\d+(?:\.\d+)?|[{DIGITS}]|[十百千萬億]", r)
    if "".join(parts) != r:
        return None
    if len(parts) == 1 and parts[0] not in UNIT:
        return float(parts[0]) if parts[0][0].isdigit() and parts[0][0] not in DIGITS else float(CN[parts[0]])
    if all(p in CN for p in parts):  # 一零五：一個字一個字唸
        return float("".join(str(CN[p]) for p in parts))
    total, section, n, last, zero, big = 0.0, 0.0, None, None, False, float("inf")
    for p in parts:
        if p in ("零", "〇"):
            if n is not None or last is None:
                return None
            zero = True
        elif p in UNIT:
            u = UNIT[p]
            if u >= 10_000:
                if n is not None:
                    section, n = section + n, None
                if not section or u >= big:
                    return None
                total, section, big, last = total + section * u, 0.0, u, u
            else:
                if n is not None and n >= 10:
                    return None
                if n is None:
                    if u != 10 or (last is not None and not zero):
                        return None
                    n = 1.0
                if zero and last is not None and last < 10_000 and u >= last / 10:  # 一百零五十張：一百零五、十張
                    return None
                if last is not None and last < 10_000 and (u >= last or u < last / 10 and not zero and r[0] in CN):  # 五千八十九：是兩個數字
                    return None
                section, n, last = section + n * u, None, u
            zero = False
        else:
            if n is not None:
                return None
            n = float(CN[p]) if p in CN else float(p)
            if p not in CN and last is not None and (n >= last or p[0] == "0"):
                return None
            if "." in p and last is not None:
                return None
    if r[-1] in "零〇":  # 一百零：後面還沒說完
        return None
    if n is not None:
        short = n < 10 and last is not None and last >= 100 and not zero  # 八千九、兩萬五：省掉最後的單位
        section += n * last / 10 if short else n
    return round(total + section, 6)


def number_at(s: str, i: int) -> tuple[float, int] | None:
    """從 i 開始最長的一個數字。「八十九一百股」要停在八十九，「五十一百股」要停在五十。"""
    m = re.compile(rf"(?:\d+(?:\.\d+)?|[{DIGITS}十百千萬億]|點(?=[\d{DIGITS}]))+").match(s, i)
    if not m:
        return None
    r = m[0]
    if len(r) > 30:
        raise Unclear("數字過長，請再說一次")
    if re.search(r"\d十", r):  # 89十二張
        raise Unclear(f"無法分辨「{r}」是哪兩個數字，請在中間停頓後再說一次")
    # 阿拉伯數字和國字只有中間隔著單位才是同一個數字（8千9、20萬）；50一百 是兩個
    for k in range(1, len(r)):
        a, b = r[k - 1], r[k]
        if (a.isascii() and a.isdigit() and b in DIGITS) or (b.isascii() and b.isdigit() and (a in DIGITS or a == "十" or a in UNIT and not r[0].isascii())):
            r = r[:k]
            break
    v = cn_value(r)
    if v is not None:
        return v, i + len(r)
    good = [k for k in range(len(r) - 1, 0, -1) if cn_value(r[:k]) is not None]
    both = [k for k in good if proper(r[k:])]
    if len(both) > 1:  # 四十五十股：四十、五十，還是四十五、十
        raise Unclear(f"無法分辨「{r}」是哪兩個數字，請在中間停頓後再說一次")
    for k in both or good:
        if cn_value(r[k:]) is not None:
            return cn_value(r[:k]), i + k
    return (cn_value(r[:good[0]]), i + good[0]) if good else None


def proper(r: str) -> bool:
    """像人說的股數：五十二、一百、兩、52。「五兩」「二五」這種一個字一個字接起來的不算，「00」也不算。"""
    v = cn_value(r)
    return bool(v) and not (len(r) > 1 and all(c in DIGITS for c in r)) and not re.match(r"0", r)


# ---------- 字典 ----------

WORDS: dict[str, tuple[str, object]] = {}


def words(kind: str, text: str, val: object = None) -> None:
    for w in text.split():
        WORDS[w] = (kind, val)


words("buy", "加碼買進了 加碼買進 加碼買了 我有買 有買 入手 買回來 買回 買進了 買進 買入 買到 買了 加買 加碼 購買 購入 買")
words("sell", "我有賣 有賣掉了 有賣掉 有賣出 有賣了 有賣 出掉 減碼 賣掉了 賣掉 賣出 賣出了 賣了 賣")
words("sell_all", "賣光 賣光了 全賣 全部賣掉 全部賣出 全賣掉 出清 清空 全部賣")
words("match", "照券商改成 照券商改 照券商 跟券商一樣 券商上面是 券商上是 券商顯示 券商寫 券商是 券商 券商庫存 券商均價 庫存 調整股數 調整股數為 調整股數成 調整股數到 調整均價 調整均價為 調整均價成 調整均價到")
words("div", "現金股利 現金股息 配息 股息 領息 股利")
words("sdiv", "股票股利 配股 配到")
words("split", "股票分割 分割成 分割為 分割後 分割 拆股")
words("tin", "轉入 轉進來 轉進 撥入 券商匯入 券商轉入")  # 單說「匯入」的看後面是股票還是錢（Lexer.read）
words("have", "新增原有持股 新增持股 原有持股 登記 本來就有 原本就有 以前就有 本來有 原本有 手上有 我有")
words("stop", "停損價 停損點 停損")
words("watch", "自選股 自選 觀察名單 觀察清單 關注清單")
words("add", "加入 加到 加進 放進 放到 放入 新增")
words("remove", "拿掉 移除 刪掉 刪除 取消 清掉 移出 去掉")
words("minus", "提了 提走 減 還款 扣款 扣掉 扣了 扣除 扣 付款 付了 付 領出來 領出 提領 提款 提出 轉出 匯出 花掉 花了 花 支出 減少 少了 少 繳")
words("plus", "存入 存進 存了 存到 存 入帳 進帳 匯入 匯進 進來 增加 多了 多 加 進 入 收")
words("led", "領到 領了 領 收到 拿到")
words("move", "轉到 轉去 轉給 轉帳到 轉帳 匯 匯到 匯給 轉了 轉")
words("loan", "信用貸款 信貸 貸款 貸款餘額 信貸餘額")
words("cash", "現金 餘額 存款")
words("set", "改成 改為 改到 變成 更新成 更新為 設成 設為 設在 設到 設定為 設定成 設定在 設定 設 調整成 調整為 調整到 調整 調成 調為 修改成 修改為 修改 變更為 變更 更新 變為 改 剩下 還剩 只剩 剩餘 剩 還有 現在有 有 是")
words("cost", "平均成本 成本")
words("each", "各自 各 分別 每人 都")
words("profit", "停利價 停利點 停利")
words("lot", "每張 一張一張")
words("income", "薪水 薪資 利息 獎金 退稅 年終")
words("spend", "房租 生活費 還了 用了 用掉 刷卡 提款機 有一筆 一筆")
words("price", "平均 成交價格 成交價 成交均價 均價 單價 價格 價位 價錢 每股 一股一股 買進價 買進價格 買進價位 買進價錢 賣出價 賣出價格 賣出價位 賣出價錢")
words("total", "總共 一共 總價 總額 合計 共花了 共 成交金額")
words("monthly", "每個月還款 每個月還 每月還款 每月還 每個月繳 每月繳 每個月付 每月付 月付 月付金 月付金額 每月應繳")
words("rate", "年利率 利率")
words("until", "還到 繳到 到期 到期日 到期年月")
words("new", "新的銀行 新的一家 新開的 新的")
words("again", "又有一筆一樣的 再記一筆一樣的")
words("ccy", "美元 美金", "USD")
words("ccy", "台幣 新台幣", "TWD")
words("nosay", "手續費 證交稅 交易稅 稅金")
words("half", "一半")
words("bankword", "銀行 帳戶 戶頭")
words("fill", "我 幫 請 了 的 把 從 在 用 以 到 去 給 跟 和 與 還 也 又 再 另外 然後 接著 接下來 就 那 個 錢 這筆 那筆 剛剛 剛才 早上 下午 中午 晚上 盤中 收盤 開盤 "
      "零股 整股 股票 個股 記帳 記錄 紀錄 記 一下 喔 哦 啊 呢 啦 嗯 呃 欸 哈囉 成交 裡面 裡 定期定額 民國 整 認賠 要記 我要記 股數 耶 這樣 而已 就是 齁 嘛 嘿 於 由 並 而且 "
      "別家券商 別的券商 別家 其他券商 元大證券 證券 直接 於是 好 US NT ETF 剛 已經 這次 那檔 這檔 一檔 活存 活期 上午 市價 我的 完成 分批 存摺 網路銀行 網銀 手上的 剩下的 被 出來 後來 這家 那家 我們 目前 現在 後 持股 總股數 配發 交割款")
LONGEST = max(map(len, WORDS))

# 有名的銀行：沒登記過的也認得出是銀行（名字後面再接「銀行」的不用列）
BANKS = ("中國信託 中信 國泰世華 國泰 台北富邦 富邦 北富銀 玉山 台新 永豐 兆豐 第一銀行 一銀 華南銀行 華南 華銀 彰化銀行 彰銀 土地銀行 土銀 合作金庫 合庫 台灣銀行 台銀 台灣企銀 台企銀 "
         "上海銀行 上海商銀 新光銀行 元大銀行 凱基 星展 渣打 滙豐 匯豐 聯邦銀行 遠東商銀 遠東銀行 王道 將來銀行 連線銀行 LINE BANK 樂天 花旗 陽信 板信 三信 台中銀行 台中銀 京城銀行 京城銀 安泰銀行 瑞興 華泰 高雄銀行 高銀 郵局").split()
SAME_BANK = {"中信": "中國信託", "一銀": "第一", "華銀": "華南", "彰銀": "彰化", "土銀": "土地", "合庫": "合作金庫", "台銀": "台灣", "台企銀": "台灣企銀", "北富銀": "台北富邦", "高銀": "高雄", "匯豐": "滙豐", "滙豐": "匯豐"}
NICKS = ("台灣50正二", "0050正二", "50正二", "元大台灣50正2", "台灣50正2", "0050正2", "50正2", "五零正二", "五十正二", "台灣50", "正二", "正2", "反一", "反1")

NEXT = ("然後", "接著", "接下來", "另外", "還有", "又", "再", "跟", "並且", "而且")  # 前後是兩件事

NOT_YET = "聽起來還沒成交，成交後再說「買進…」或「賣出…」"
NO_ORDER = "這裡不能下單。已經成交的，請說「買進…」或「賣出…」"
DONE = "買了|買進了|買到|賣了|賣掉了|賣出了|成交|記"
HOLD = [  # 整句先看：不是在說一件已經發生的事，就不記
    (rf"[{NUMCH}]幾|幾[百千萬]|[{NUMCH}塊元]多(?!少)", "請說確切的數字"),
    (r"[?？]|嗎|多少|可不可以|能不能|要不要|該不該|怎麼|是不是|幾[股張塊元檔]", "這裡只能記帳，不能回答問題。要記帳請說「買進…」或「賣出…」"),
    (r"幫我買|幫我賣|替我買|替我賣|掛單|委託|下單|請買|請賣|限價", NO_ORDER),
    (rf"^(?!.*(?:{DONE})).*(?:幫我|替我|請).*(?:買|賣|出清)", NO_ORDER),
    (r"想買|想賣|打算|準備要?買|準備要?賣|預計|明天|(?<!大)後天|下個?週|下個?禮拜|下個?星期|下個?月|如果|要是|假如|考慮|應該買|應該賣|要買|要賣|會買|會賣|要[用把在以].*[買賣]", NOT_YET),
    (r"(?:[就再去]|(?<!後)來)(?:買|賣|加碼|出清|全部賣|全賣)(?!了|進了|掉了|出了|到)|(?<!然)後再?(?:買|賣)(?!了|進了|掉了|出了|到)", NOT_YET),
    (rf"^(?=.*[買賣清]).*(?<![買賣])到\s*[{NUMCH}.點]+\s*[塊元]", "聽起來是條件單，還沒成交。成交後再說「買進…」或「賣出…」"),
    (rf"(?<![買賣領收拿存轉匯])到\s*[{NUMCH}.點]+\s*[塊元]?\s*(?:就|再|的?時候?)?\s*(?:買|賣|加碼|出清)", "聽起來是條件單，還沒成交。成交後再說「買進…」或「賣出…」"),
    (rf"就十|是十[{DIGITS}]?\s*[塊元股張]", "「就十」「是十」聽不出是十、九十還是四十，請去掉「就」「是」再說一次"),
    (r"(?:好了|吧)[\s。.!！]*$", NOT_YET),
    (r"以為|聽說|據說|假裝|測試|開玩笑", "不確定有沒有成交，請確認後再說一次"),
    (r"負(?![責擔])|(?<![\d/.])[-−]\s*(?:NT|US)?\s*\$?\s*\d", "不能用負數。減少請說「扣」或「領出」多少"),
    (r"不對|不是|說錯|講錯|等一下|等等|更正|應該是|改口", "聽起來有改口，請從頭再說一次"),
    (r"沒有?買|沒有?賣|不要?買|不要?賣|(?<![分特個])別[買賣]|還沒|不用|沒有", "聽到「沒有」或「不要」，不確定要不要記，請再說一次"),
    (rf"大概|大約|左右|差不多|好像|可能|以下|以上|上下|之間", "請說確切的數字"),
    (rf"(?:加|加碼)到\s*[{NUMCH}]+\s*[股張]", "這是總股數，還是這次買進的股數？買進請說「買進幾股」，總股數請說「券商顯示幾股」"),
]
UNDO = re.compile(rf"^(?:幫我|請|我要|把)*\s*(?:復原|還原|撤銷|取消|刪掉)?\s*(?:最近|最後|上面|剛剛|剛才)?(?:記)?的?(?:上一筆|前一筆|那一筆|這一筆|那筆|這筆|一筆|(第?)\s*([{NUMCH}]+)\s*[筆號次])?\s*(?:記錄|紀錄)?\s*(?:復原|還原|撤銷|取消|不要了|不算|刪掉)?[。.!！ ]*$")
UNDO_WORD = re.compile(r"復原|還原|撤銷|(?:取消|刪掉).{0,4}(?:剛剛|剛才|上一筆|那筆|這筆|第)|(?:剛剛|剛才|上一筆|那筆|這筆).{0,6}(?:取消|不要了|不算|刪掉)")
PAID = re.compile(r"(?:這|那)?(?:是|就是|算)(?:剛剛|剛才|之前|上次|前面|昨天|前天|今天|那天)*的?(?:買賣?|賣).{0,14}?的(?:錢|那筆錢?)|買賣的錢")


def undo_of(s: str) -> dict | None:
    if not UNDO_WORD.search(s):
        return None
    m = UNDO.match(s)
    if not m:
        raise Unclear("復原請單獨說，例如「復原剛剛那筆」或「復原第 3 筆」")
    if m[2] and not m[1]:
        raise Unclear("一次只能復原一筆，請說「復原剛剛那筆」或「復原第 3 筆」")
    n = cn_value(m[2]) if m[2] else None
    if m[2] and (n is None or n != int(n) or n < 1):
        raise Unclear("無法辨識是第幾筆，請再說一次，例如「復原第 3 筆」")
    return {"undo": int(n) if n else None}


# ---------- 日期 ----------

DAYS = {"大前天": 3, "前天": 2, "昨天": 1, "昨日": 1, "昨晚": 1, "今天": 0, "今日": 0, "今早": 0, "今晚": 0}
WEEK = {c: i for i, c in enumerate("一二三四五六日")} | {"天": 6} | {str(i + 1): i for i in range(6)}
N2 = rf"\d{{1,2}}|[{DIGITS}十]{{1,3}}"
DATE = re.compile("|".join([
    "(?P<rel>大前天|前天|昨天|昨日|昨晚|今天|今日|今早|今晚)",
    rf"(?P<y>\d{{4}}|1\d\d(?=\s*年))\s*[-/年.]\s*(?P<m>{N2})\s*[-/月.]\s*(?P<d>{N2})\s*[日號]?",
    rf"(?P<lm>上上個?月|上個?月|這個?月|本月)\s*(?P<d5>{N2})\s*[日號]?",
    rf"(?P<yy>今年|去年)?\s*(?P<m2>{N2})\s*月\s*(?P<d2>{N2})\s*[日號]?",
    r"(?P<yy3>今年|去年)?\s*(?<![\d/])(?P<m3>\d{1,2})/(?P<d3>\d{1,2})(?![\d/])",
    r"(?P<wk>上上|上|這|本)?個?(?:週|周|星期|禮拜)(?P<w>[一二三四五六日天1-6])",
    rf"(?P<d4>{N2})\s*[日號]",
]))
MONTH = re.compile(rf"(?P<y>\d{{2,4}}|[{DIGITS}]{{4}}|[一二三四五六七八九十百]{{3,6}})\s*年\s*(?P<m>{N2})\s*月(?!\s*(?:{N2})\s*[日號])")


def day_at(s: str, i: int, today: date) -> tuple[date, int, str | None] | None:
    m = DATE.match(s, i)
    if not m:
        return None
    if s.startswith("上上上", i):
        raise Unclear("請直接說幾月幾日")
    g, raw = m.groupdict(), m[0].strip()
    num = lambda x: int(cn_value(x) or 0)  # noqa: E731
    say = None
    try:
        if g["rel"]:
            d = today - timedelta(days=DAYS[g["rel"]])
        elif g["y"]:
            d = date(int(g["y"]) + (1911 if int(g["y"]) < 200 else 0), num(g["m"]), num(g["d"]))
        elif g["w"]:
            back = (today.weekday() - WEEK[g["w"]]) % 7
            if g["wk"] in ("上", "上上"):
                d = today - timedelta(days=today.weekday() + 7 * (1 if g["wk"] == "上" else 2) - WEEK[g["w"]])
                say = f"「{raw}」是 {d.month}/{d.day}，不對的話請直接說幾月幾日"
            else:
                d = today - timedelta(days=back)
                if g["wk"] and d.isocalendar()[1] != today.isocalendar()[1]:
                    raise Unclear(f"「{raw}」晚於今天，請再說一次日期")
        elif g["d5"]:
            d = today.replace(day=1)
            for _ in range(g["lm"].count("上")):
                d = (d - timedelta(days=1)).replace(day=1)
            d = d.replace(day=num(g["d5"]))
            if d > today:
                raise Unclear(f"「{raw}」晚於今天，請再說一次日期")
        elif g["d4"]:
            n = num(g["d4"])
            last = today.replace(day=1) - timedelta(days=1)
            if not 1 <= n <= 31 or today.day < n > last.day:
                raise Unclear(f"「{raw}」晚於今天或日期不存在，請再說一次日期")
            d = today.replace(day=n) if n <= today.day else last.replace(day=n)
            say = f"「{raw}」是 {d.month}/{d.day}，不對的話請直接說幾月幾日" if n > today.day else None
        else:
            mm, dd = num(g["m2"] or g["m3"]), num(g["d2"] or g["d3"])
            year = g["yy"] or g["yy3"]
            d = date(today.year - (year == "去年"), mm, dd)
            if d > today and not year:
                d = date(today.year - 1, mm, dd)
                if (today - d).days > 120:  # 差太多就不當成去年：多半是聽錯
                    raise Unclear(f"「{raw}」晚於今天。如果是去年，請在前面加「去年」")
    except ValueError as e:
        if isinstance(e, Unclear):
            raise
        raise Unclear(f"「{raw}」日期不存在，請再說一次日期") from None
    end = m.end()
    if not g["w"] and (x := re.compile(r"\s*[(（]?\s*(?:週|星期|禮拜)([一二三四五六日天])\s*[)）]?").match(s, end)):  # 12月24日星期四
        if WEEK[x[1]] != d.weekday():
            raise Unclear(f"{d.month}/{d.day} 是星期{'一二三四五六日'[d.weekday()]}，請再說一次日期")
        end = x.end()
    return d, end, say


# ---------- 切成一塊一塊 ----------

def flat(s: str) -> str:
    return "".join(unicodedata.normalize("NFKC", s).split()).upper().replace("臺", "台")


def bank_short(s: str) -> str:
    x = flat(s)
    for w in ("商業銀行", "銀行", "信貸", "貸款", "現金", "帳戶"):
        x = x.replace(w, "")
    return x or flat(s)


class Lexer:
    def __init__(self, s: str, w: World):
        self.s, self.w, self.out, self.notes, self.stock_in = s, w, [], [], False
        stock = {flat(n): n for n in [*w.names, *NICKS] if len(flat(n)) >= 2}
        self.stocks: dict[str, list[str]] = {}  # 第一個字 → 名字，長的先：全部有兩三千個，不用每個都比
        for k in sorted(stock, key=len, reverse=True):
            self.stocks.setdefault(k[0], []).append(k)
        mine = {flat(b): b for b in w.banks} | {bank_short(b): b for b in w.banks if len(bank_short(b)) >= 2}
        for b in w.banks:  # 登記「國泰世華」、說「國泰」；登記「中國信託」、說「中信」
            k = bank_short(b)
            mine.update({k[:n]: k[:n] for n in range(2, len(k)) if k[:n] in BANKS and k[:n] not in mine})
            mine.update({x: b for x, y in SAME_BANK.items() if y == k and x not in mine})
        self.banks = {**{flat(b): b for b in BANKS if flat(b) not in mine}, **mine}
        self.bank_keys = sorted(self.banks, key=len, reverse=True)
        self.lists = sorted((flat(x) for x in w.lists if len(flat(x)) >= 2), key=len, reverse=True)

    def add(self, kind, val, i, j, **kw):
        self.out.append(Tok(kind, val, self.s[i:j], i, j, **kw))
        return j

    def fits(self, key: str, i: int) -> int | None:
        """從 i 開始是不是這個名字（中間有空白也算）。回傳結束的位置。"""
        j = i
        for c in key:
            while j < len(self.s) and self.s[j] == " " and j > i:
                j += 1
            if j >= len(self.s) or self.s[j] != c:
                return None
            j += 1
        if key[0].isascii() and key[0].isalnum() and i and self.s[i - 1].isascii() and self.s[i - 1].isalnum():
            return None
        if key[-1].isascii() and key[-1].isalpha() and j < len(self.s) and self.s[j].isascii() and self.s[j].isalpha():
            return None
        return j

    def named(self, keys: list[str], i: int) -> tuple[str, int] | None:
        for k in keys:
            if (j := self.fits(k, i)) is not None:
                return k, j
        return None

    def run(self) -> None:
        s, i = self.s, 0
        while i < len(s):
            if s[i] in " ,，。、;；.!！:：~…·「」\"'()（）\n@-$":
                if s[i] in "。;；\n,，、":
                    self.add("stopmark", s[i] in "。;；\n", i, i + 1)
                i += 1
                continue
            i = self.one(i)

    def one(self, i: int) -> int:
        s = self.s
        if m := PAID.match(s, i):
            return self.add("paid", True, i, m.end())
        if m := MONTH.match(s, i):
            y = int(cn_value(m["y"]) or 0)
            y += 2000 if y < 100 else 1911 if y < 200 else 0
            mm = int(cn_value(m["m"]) or 0)
            if not 1 <= mm <= 12:
                raise Unclear(f"「{m[0].strip()}」不存在，請再說一次到期年月")
            return self.add("month", f"{y:04d}-{mm:02d}", i, m.end())
        if d := day_at(s, i, self.w.today):
            if d[2]:
                self.notes.append(d[2])
            return self.add("date", d[0].isoformat(), i, d[1])
        # 早上九點、九點半買、9:05：幾點不用記。早上十點二十買…：分不出是時間還是價錢
        if m := re.compile(rf"(?:早上|上午|下午|中午|晚上|今早)\s*(?:十[一二]?|[一二兩三四五六七八九]|1[0-2]|[1-9])\s*(?:點|:)\s*(?:半|整|(?<=:)\d\d|(?:{N2})\s*分)?").match(s, i):
            if re.match(rf"\s*[{NUMCH}]", s[m.end():]):
                raise Unclear("不用說幾點，請再說一次")
            return m.end()
        if m := re.compile(r"(?:十[一二]?|九|1[0-2]|9)\s*點\s*半(?=\s*(?:買|賣|加碼))|(?:9|1[0-3])\s*:\s*\d\d(?!\d)").match(s, i):
            return m.end()
        if m := re.compile(r"都\s*是?\s*(?:在\s*)?").match(s, i):  # 都是昨天：每一筆
            if d := day_at(s, m.end(), self.w.today):
                return self.add("alldate", d[0].isoformat(), i, d[1])
        if m := re.compile(r"上上上").match(s, i):
            raise Unclear("請直接說幾月幾日")
        # 增加到二十萬、存到二十萬：是變成多少，不是多了多少
        if m := re.compile(rf"(?:增加|減少|提高|降|升|減|加|扣|存|多|少|剩)[到為成](?=\s*[{NUMCH}])").match(s, i):
            return self.add("set", None, i, m.end())
        if m := re.compile(r"(?:一兩|兩三|三四|四五|五六|六七|七八|八九)(?=[百千萬張股塊元])").match(s, i):
            raise Unclear(f"無法辨識「{m[0]}」，例如 89 請說「八十九」")
        if m := re.compile(rf"(?:一|1)\s*股?\s*(?:變成|變為|變|拆成|拆為|拆|分割成|分割為|分成|分|換)\s*(?=[{NUMCH}])").match(s, i):
            if n := number_at(s, m.end()):
                j = re.compile(r"\s*股").match(s, n[1])
                return self.add("ratio", n[0], i, j.end() if j else n[1])
        # 名字、銀行、字典：長的先；一樣長的字典先，再來是登記過的銀行
        word = next((s[i:i + n] for n in range(min(LONGEST, len(s) - i), 0, -1) if s[i:i + n] in WORDS), None)
        stock, bank = self.named(self.stocks.get(s[i], ()), i), self.named(self.bank_keys, i)
        wl, sl, bl = len(word or ""), stock[1] - i if stock else 0, bank[1] - i if bank else 0
        if lst := self.named(self.lists, i):
            if lst[1] - i > max(wl, sl, bl) - (1 if any(t.kind == "watch" for t in self.out) else 0) and re.search("自選|觀察|關注", s):
                if "自選" in lst[0] and not any(t.kind == "watch" for t in self.out) and "自選" not in s[lst[1]:]:  # 加到我的自選：組名本身就說了是自選股
                    self.add("watch", None, i, i)
                return self.add("list", lst[0], i, lst[1])
        if bl and bl >= wl and bl >= sl:
            if j := re.compile(r"\s*(?:證券|券商)").match(s, bank[1]):  # 用國泰證券買：是券商，不是銀行
                return j.end()
            j = re.compile(r"\s*(?:商業銀行|銀行|帳戶|戶頭)").match(s, bank[1])
            return self.add("bank", self.banks[bank[0]], i, j.end() if j else bank[1], role="both" if bl == sl else "")
        if sl > wl:
            return self.add("stock", s[i:stock[1]], i, stock[1], role="bankish" if re.search("銀(行)?$", stock[0]) else "")
        if j := self.code(i):
            return j
        if wl and not (word in ("一股一股",)):
            kind, val = WORDS[word]
            return self.add(kind, val, i, i + wl)
        if n := number_at(s, i):
            return self.number(i, *n)
        return self.unknown(i)

    def code(self, i: int) -> int | None:
        s, codes = self.s, self.w.codes
        if i and s[i - 1].isascii() and s[i - 1].isalnum() and not (self.out and self.out[-1].end == i and self.out[-1].kind != "what"):
            return None
        if m := re.compile(r"[A-Z][A-Z.\-]{0,6}(?![A-Z])").match(s, i):
            t = m[0].rstrip(".-")
            if t in codes and t not in ("US", "NT", "ATM", "USD", "TWD", "NTD"):
                return self.add("stock", t, i, i + len(t))
            if t in ("USD", "TWD", "NTD"):
                return self.add("ccy", "USD" if t == "USD" else "TWD", i, i + len(t))
        after = lambda j: re.compile(r"\s*(?:股(?![息利票數]|價(?![格錢位]))|張|塊|元|圓|點|萬|億|%|趴|\.\d)").match(s, j)  # noqa: E731
        if m := re.compile(r"\d{4,6}[A-Z]?(?![\dA-Z])").match(s, i):
            t = m[0]
            if not after(m.end()):
                if t[-1].isalpha() or t.startswith("0"):
                    return self.add("stock", t, i, m.end())
                if t in codes:
                    return self.add("maybe", t, i, m.end())
        elif m := re.compile(r"\d{4,6}[A-Z](?=\d)").match(s, i):  # 00981A200股
            return self.add("stock", m[0], i, m.end())
        # 零零五零、五零、零零六三一L：一個字一個字唸的代號，後面常常直接接股數
        if m := re.compile(rf"[{DIGITS}]{{2,6}}").match(s, i):
            for n in range(len(m[0]), 1, -1):
                t, j = "".join(str(CN[c]) for c in m[0][:n]), i + n
                if n >= 4 and (x := re.compile(r"\s*([A-Z])(?![A-Z])").match(s, j)) and t + x[1] in codes:
                    return self.add("stock", t + x[1], i, x.end())
                if (n >= 4 and t in codes or t == "50") and not after(j):
                    return self.add("stock", s[i:j], i, j)
        return None

    def number(self, i: int, v: float, j: int) -> int:
        s = self.s
        def after(p):
            m = re.compile(r"\s*(?:" + p + ")").match(s, j)
            k = m and m.end() - 1
            return None if m and s[k] == "元" and self.named(self.stocks.get("元", ()), k) else m  # 三千 元大高股息：元是名字的，不是錢
        if re.fullmatch(rf".*[百千萬][{DIGITS[2:]}]", s[i:j]) and after("零股|股(?![息利票數]|價(?![格錢位]))|張"):  # 一千二百一張：1,210 張，還是 1,200 塊、一張
            raise Unclear(f"「{s[i:j]}{after('零股|股|張')[0].strip()}」無法分辨數字，請在價格後加「元」再說一次")
        if j - i > 1 and all(c in DIGITS for c in s[i:j]) and after("零股|股(?![息利票數]|價(?![格錢位]))|張"):  # 五一張：前面多半還有一個價錢的零頭
            raise Unclear(f"「{s[i:j]}{after('零股|股|張')[0].strip()}」無法分辨數字，請在中間停頓後再說一次")
        # 數字後面直接是股、張，中間又有小數點：四十點五兩張
        if "點" in s[i:j] and after("零股|股(?![息利票數]|價(?![格錢位]))|張"):
            r = s[i:j]
            cut = [k for k in range(r.index("點") + 2, len(r)) if proper(r[k:])]
            if len(cut) != 1:
                raise Unclear(f"「{r}」無法分辨價格和股數，請在中間停頓後再說一次")
            return self.add("bare", cn_value(r[:cut[0]]), i, i + cut[0])
        if m := after("零股|股(?![息利票數]|價(?![格錢位]))"):
            if re.fullmatch(r"0\d{4,}|\d{7,}", s[i:j]):
                raise Unclear(f"「{s[i:m.end()]}」無法分辨代號和股數。請在代號後停頓，再說一次")
            return self.add("shares", v, i, m.end())
        if m := after("張半"):
            return self.lots(i, v * 1000 + 500, m.end())
        if m := after("張"):
            return self.lots(i, v * 1000, m.end())
        if m := after("塊|元"):
            if x := self.cents(v, m.end()):
                return self.money(i, *x)
        if m := after("塊半"):
            return self.money(i, v + 0.5, m.end())
        if m := after("塊錢|塊|元|圓|美元|美金|美刀|台幣|新台幣"):
            return self.money(i, v, m.end(), "USD" if "美" in m[0] else "TWD" if "台" in m[0] else None)
        if m := after("%|趴|啪|帕"):
            return self.add("pct", v, i, m.end())
        return self.add("bare", v, i, j)

    def cents(self, v: float, j: int) -> tuple[float, int] | None:
        """塊後面的零頭：八十九塊五、15塊2毛5、八十九塊零五。後面緊接著股數的（四十塊五兩張），只有一種切法才收。"""
        if v != int(v):
            return None
        s, d = self.s, r"[一二兩三四五六七八九1-9]"
        unit = re.compile(r"\s*(?:零股|股(?![息利票數]|價(?![格錢位]))|張)")
        found: list[tuple[str, int]] = []
        run = re.compile(rf"[{NUMCH}]*").match(s, j)[0]
        if m := re.compile(rf"({d})[毛角]").match(s, j):
            n, k = str(CN.get(m[1], m[1])), m.end()
            more = re.compile(rf"[{NUMCH}]*").match(s, k)[0]
            split = bool(re.match(d, more)) and not re.match(r"\d\d", more)  # 阿拉伯數字不能從中間切開
            if unit.match(s, k + len(more)) and more:  # 二毛五一張、五毛3500股、二毛五十五股（後面這種兩個意思都通）
                split = split and proper(more[1:])
                if split and proper(more):
                    raise Unclear(f"「{whole(v)}塊{m[0]}{more}{s[k + len(more)]}」無法分辨價格和股數，請在中間停頓後再說一次")
            else:
                split = split and len(more) == 1
            if split:
                n, k = n + str(CN.get(more[0], more[0])), k + 1
            if s[k:k + 1] == "分":
                k += 1
            return float(f"{int(v)}.{n}"), k
        if m := re.compile(rf"[零〇]({d})分|({d})({d})分").match(s, j):
            return float(f"{int(v)}." + "".join(str(CN.get(c, c)) for c in m[0][:-1])), m.end()
        for m in filter(None, (re.compile(p).match(s, j) for p in (rf"[零〇]({d})", rf"({d})", rf"({d})({d})"))):
            rest = s[m.end():j + len(run)]
            nxt = s[m.end():m.end() + 1]
            mixed = bool(rest) and m[0][-1].isdigit() and m[0][-1] in "123456789" and rest[0] in DIGITS or bool(rest) and m[0][-1] in DIGITS and rest[0].isascii()
            n = ("0" if m[0][0] in "零〇" else "") + "".join(str(CN.get(c, c)) for c in m.groups())
            if not rest and not re.match(r"[.點股張塊元月日號年/毛角分]", nxt) or mixed or rest and proper(rest) and unit.match(s, j + len(run)):
                found.append((n, m.end()))
        plain = bool(run) and proper(run) and unit.match(s, j + len(run)) is not None
        if len(found) + plain > 1 and unit.match(s, j + len(run)):
            raise Unclear(f"「{whole(v)}塊{run}{s[j + len(run):j + len(run) + 1]}」無法分辨價格和股數，請在中間停頓後再說一次")
        if not found or plain:
            return None
        n, end = max(found, key=lambda x: x[1])
        return float(f"{int(v)}.{n}"), end

    def lots(self, i: int, v: float, j: int) -> int:
        """1張350股、一張又五十股。中間停頓、又沒說「又」的，可能是下一檔的股數，不接。"""
        if m := re.compile(r"\s*(?:又|零|加|跟|和)\s*|").match(self.s, j):
            n = number_at(self.s, m.end())
            if n and (e := re.compile(r"\s*(?:零股|股(?![息利票數]|價(?![格錢位])))").match(self.s, n[1])) and n[0] < 1000 and v % 1000 == 0 \
                    and not (n[0] == 1 and re.compile(rf"\s*(?:是|要)?\s*[{NUMCH}]").match(self.s, e.end())):  # 一張一股八十九塊：一股是「每股」
                return self.add("shares", v + n[0], i, e.end(), role="lots" if m[0].strip() else "joined")
        return self.add("shares", v, i, j, role="lots")

    def money(self, i: int, v: float, j: int, ccy: str | None = None) -> int:
        m = re.compile(r"\s*(美元|美金|美刀|台幣|新台幣)").match(self.s, j) if not ccy else None
        if m:
            ccy, j = ("USD" if "美" in m[1] else "TWD"), m.end()
        return self.add("money", round(v, 4), i, j, ccy=ccy)

    def unknown(self, i: int) -> int:
        if self.out and self.out[-1].kind == "what" and self.out[-1].end == i:
            t = self.out[-1]
            t.end, t.raw = i + 1, self.s[t.at:i + 1]
            return i + 1
        return self.add("what", None, i, i + 1)

    def read(self, codes: tuple[bool, ...], stock_in: bool = False) -> list[Tok]:
        """codes：「2330」這種可能是代號、也可能是價錢的四位數，這次每一個當不當代號（hear 會全部試過）。
        stock_in：「匯入」後面是股票的當成轉入；照銀行入帳的意思聽不懂時才試。"""
        s, toks = self.s, [replace(t) for t in self.out]
        pick = iter(codes)
        for t in toks:
            if t.kind == "maybe":
                t.kind, t.val, t.role = ("stock", t.raw, "code") if next(pick) else ("bare", float(t.raw), "code")
        line = [t for t in toks if t.kind not in ("fill", "stopmark")]
        for a, t, b in zip([None, *line], line, [*line[1:], None]):
            if t.role != "code":
                continue
            t.role, left, right = "", a.kind if a else "", b.kind if b else ""
            used = re.search(r"[用以]\s*$", s[:t.at])
            must = not used and "的" not in s[t.end:t.end + 2] and (
                right == "stock" and left in ("", "buy", "sell", "stock", "div", "stop", "watch")  # 買了 2330 跟 0050 一百股
                or right == "shares" and left in ("buy", "sell", "match")  # 買 2330 一張 1216
                or right in ("stop", "div", "sdiv", "match", "split") and not left or left in ("stop", "div") and right in ("set", "money", "bare", "maybe"))
            if must and t.kind == "bare" or used and right in ("buy", "sell") and t.kind == "stock":
                raise Unclear(f"「{t.raw}」是代號還是價格？價格請加「元」再說一次")
        # 丁丁銀行：不認得的字接「銀行」就是一家銀行
        out: list[Tok] = []
        for t in toks:
            if t.kind == "bankword":
                if out and out[-1].kind == "what" and out[-1].end == t.at and t.raw == "銀行":
                    p = out[-1]
                    p.kind, p.val, p.raw, p.end = "bank", p.raw + t.raw, p.raw + t.raw, t.end
                    out[-1].val = p.raw
                elif t.raw == "銀行" and not (out and out[-1].kind == "bank"):
                    t.kind = "what"
                    out.append(t)
                continue
            out.append(t)
        # 名字後面緊接著不認得的字：南亞課、台積店，多半是聽錯，不能只拿前半
        for a, b in zip(out, out[1:]):
            whole_bank = a.kind == "bank" and (a.raw.endswith("銀行") or flat(a.raw) in {flat(x) for x in self.w.banks})
            if a.kind in ("stock", "bank") and b.kind == "what" and a.end == b.at and not a.raw[-1].isdigit() and not whole_bank:
                raise Unclear(f"無法辨識「{a.raw}{b.raw}」" + ("，請改用股票代號" if a.kind == "stock" else "。股票請用代號，銀行請再說一次名稱"))
            if a.kind == "what" and b.kind == "stock" and a.end == b.at and not b.raw[0].isascii():
                raise Unclear(f"無法辨識「{a.raw}{b.raw}」，請改用股票代號")
        # 用富邦買了…：說的是在哪裡買，不是要改那家的現金
        for k, t in enumerate(out):
            if t.kind == "bank" and k + 1 < len(out) and out[k + 1].kind in ("buy", "sell") and re.search(r"(?:用|在|透過)\s*$", s[:t.at]):
                t.kind = "aside"
        # 數字前面說了是什麼
        for k, t in enumerate(out):
            if t.kind not in ("money", "bare", "pct"):
                continue
            j = k - 1
            while j >= 0 and out[j].kind in ("set", "fill", "ccy"):
                j -= 1
            if j >= 0 and out[j].kind in ("price", "cost", "lot", "total", "monthly", "rate", "nosay"):
                t.role = out[j].kind
            elif j >= 0 and out[j].raw.startswith("調整均價"):  # 調整均價七十五塊三
                t.role = "price"
            elif j >= 0 and out[j].kind == "loan" and out[j].raw.endswith("餘額"):  # 貸款餘額四十萬：和「還剩」一樣
                t.role = "set"
            elif k and out[k - 1].kind == "set":
                t.role = "set"
                if k > 1 and out[k - 2].kind in ("money", "bare", "pct") and out[k - 1].raw not in ("是", "有"):
                    raise Unclear(f"同時有「{out[k - 2].raw}」和「{t.raw}」，請只說更新後的數字")
            elif re.search(r"用\s*$", s[:t.at]):
                t.role = "used"
            if t.kind == "pct" or t.role == "rate":
                t.kind, t.role = "pct", ""
        for t in out:
            if t.kind == "nosay" or t.role == "nosay":
                raise Unclear("手續費和證交稅會自動計算，不用說，請再說一次")
            if t.kind == "half":
                raise Unclear("請直接說幾股，「一半」算不出股數")
        real: list[Tok] = []
        pause = ""
        for k, t in enumerate(out):
            if t.kind == "stopmark":
                pause = "stop" if t.val or pause == "stop" else pause or "comma"
                continue
            after = next((x.kind for x in out[k + 1:] if x.kind not in ("fill", "stopmark")), "")
            if t.kind == "fill" or t.raw == "還有" and (after in ("stock", "bank", "date", "buy", "sell") or pause):  # 還有 2330 一張：是「另外」
                if t.raw in NEXT and pause != "stop" and not (t.raw in ("又", "再") and real and real[-1].kind == "date"):  # 昨天又賣：不是分開的兩件
                    pause = "and"
                continue
            t.pause, pause = pause, ""
            real.append(t)
        # 台積電2330：名字和代號都說了，是同一檔
        for a, b in list(zip(real, real[1:])):
            if a.kind == b.kind == "stock" and (x := sid_of(self.w, str(a.val))) and x == sid_of(self.w, str(b.val)):
                b.pause = a.pause or b.pause
                real.remove(a)
        # 匯入 0050 一百股、0050 匯入一百股：說的是股票，和轉入一樣。甲銀行匯入五千、賣掉之後匯入甲銀行的是錢，不動
        some = [x for x in real if x.kind in ("stock", "bank")]
        named = lambda x: x.kind == "stock" or x.kind == "what" and len(x.raw) >= 2 and not some  # noqa: E731
        for k, t in enumerate(real):
            if not stock_in or t.kind != "plus" or t.raw != "匯入":
                continue
            had, more = ([x for x in part if x.kind != "date"] for part in (real[:k], real[k + 1:]))
            own = not had or more and PAUSE[t.pause] > PAUSE[real[k + 1].pause]  # 前面停頓過才是新的一件：「賣了甲…匯入，乙…」的匯入是前面那筆錢
            front = own and more and (named(more[0]) or more[0].kind == "shares" and len(more) > 1 and named(more[1]))  # 匯入 0050 一百股、匯入一百股 0050
            inside = had and named(had[-1]) and more and more[0].kind == "shares"  # 0050 匯入一百股
            behind = len(had) == 2 and named(had[0]) and had[1].kind == "shares" and (not more or more[0].kind in ("price", "cost"))  # 0050 一百股匯入，均價八十
            if front or inside or behind:
                t.kind, self.stock_in = "tin", True
        # 停損賣掉一百股：是賣出，不是設停損價
        for a, b in list(zip(real, real[1:])):
            if a.kind in ("stop", "profit") and b.kind in ("sell", "sell_all"):
                b.pause = a.pause
                real.remove(a)
        if any(t.kind == "profit" for t in real):
            raise Unclear("目前只能設停損價，不能設停利價")
        if any(t.kind == "each" for t in real):
            raise Unclear("聽不懂「各」「分別」，請一檔一檔、一家一家說")
        # 買五十 一百股：前面沒有股票、後面接著股數的「五十」是 0050
        for k, t in enumerate(real):
            if t.kind == "bare" and t.val == 50 and not t.role and k + 1 < len(real) and real[k + 1].kind == "shares" and not (k and real[k - 1].kind == "stock") \
                    and any(x.kind in ("buy", "sell", "have", "tin", "match", "sdiv") for x in real[:k] + real[k + 1:]) and not any(x.kind in ("minus", "plus") for x in real[max(0, k - 1):k]):
                t.kind, t.val = "stock", t.raw
        # 全部賣掉
        for t in real:
            if t.kind == "sell_all":
                t.kind, t.val = "sell", "all"
        # 賣了0050全部
        for a, b in list(zip(real, real[1:])):
            if a.kind == "stock" and b.kind == "what" and b.raw == "全部" and not re.match(r"[存進匯轉領]", s[b.end:]) and (x := [t for t in real if t.kind == "sell"]) and not any(t.kind == "shares" for t in real):
                x[0].val = "all"
                real.remove(b)
        # 找不到股票的動作旁邊有一段不認得的字：可能是只說了名字的一部分，交給 voice.find_stock（只有一檔像才用，而且會說出來）
        acts = [t for t in real if t.kind in ("buy", "sell", "div", "sdiv", "have", "stop", "watch", "split", "tin")]
        odd = [t for t in real if t.kind == "what" and len(t.raw) >= 2]
        if acts and len(odd) == 1 and not any(t.kind == "stock" for t in real):
            odd[0].kind, odd[0].val = "stock", odd[0].raw
        return real


# ---------- 一組字 → 一項 ----------

PAUSE = {"": 0, "comma": 1, "and": 2, "stop": 3}  # 停得多久
WEAK = ("是", "有", "剩", "剩下", "剩餘", "還剩", "只剩", "還有", "現在有")  # 可能只是在講行情、講剩多少，不能當成要改
STOCK_ACTS = ("buy", "sell", "match", "div", "sdiv", "split", "tin", "have", "stop", "watch")
KIND = {"div": "cash_dividend", "sdiv": "stock_dividend", "tin": "transfer_in"}
DO = {"buy": "買進", "sell": "賣出", "match": "調整股數、均價", "div": "現金股利", "sdiv": "股票股利", "split": "股票分割", "tin": "匯入", "have": "新增原有持股", "stop": "停損價", "watch": "自選股"}
LABELS = ("price", "total", "monthly", "rate", "until")


@dataclass
class Made:
    change: dict | None = None
    why: str = ""
    bad: float = 0  # 差多少才說得通：0 是聽懂了，1 是只少一樣，越大越不像
    acts: tuple = ()


def whole(x: float) -> float | int:
    return int(x) if x == int(x) else x


def no(why: str, bad: float = 1, acts=()) -> Made:
    return Made(None, why, bad, tuple(acts))


def is_us(sid: str | None) -> bool:
    return bool(sid) and sid[0].isascii() and sid[0].isalpha()


def sid_of(w: World, said: str) -> str | None:
    """說的是哪一檔，只拿來看是不是美股、「全部」是幾股；真正記到哪一檔是 voice.find_stock 決定的，兩邊要一樣。"""
    q = flat(said)
    if q in w.codes:
        return q
    if q in w.names:
        return w.names[q]
    q = q.replace("正二", "正2").replace("五十", "50")
    q = "".join(str(CN.get(c, c)) for c in q)
    if q in w.codes:
        return q
    like = [k for k in w.held if any(x == k and q in flat(n) for n, x in w.names.items())]
    nick = "0050" if q in ("50", "台灣50") else "00631L" if q in ("正2", "50正2", "0050正2", "台灣50正2") else None
    if nick and not (q == "正2" and like):
        return nick
    return like[0] if len(like) == 1 else None


def spaced(name: str) -> str:
    return name + " " if name[-1].isascii() else name


def count(t: Tok, us: bool, name: str) -> int:
    if us and t.role in ("lots", "joined"):
        raise Unclear(f"美股沒有「張」，{name}請說幾股")
    if t.val != int(t.val) or t.val < 1:
        raise Unclear("股數只能是整數，不足 1 股的不能記")
    return int(t.val)


def stock_group(g: list[Tok], w: World, before: dict | None) -> Made:
    """before：前面那項（沒說動作的「2330 一張 1000 塊」跟著前面的買或賣）。"""
    by: dict[str, list[Tok]] = {}
    for t in g:
        by.setdefault(t.kind, []).append(t)
    said = by["stock"][0].raw.strip()
    said = str(by["stock"][0].val).strip()
    sid = sid_of(w, said)
    us, S = is_us(sid), spaced(said)  # noqa: N806
    acts = [k for k in STOCK_ACTS if k in by]
    side = {"買": "buy", "賣": "sell"}
    told = {side[t.raw[0]] for t in by.get("price", []) if t.raw[0] in side}  # 說了「賣出價」：就是賣出
    if len(told) > 1 or told and {"buy", "sell"} & set(acts) - told:
        return no(f"{S}的價格是買進價還是賣出價？請只說一個", 2, acts)
    if told and not acts:
        acts = list(told)
    if "watch" in acts and "tin" in acts:
        acts.remove("tin")
    if "have" in acts and "match" in acts:
        acts.remove("have")
    if len(acts) > 1:
        return no(f"{S}同時有「{DO[acts[0]]}」和「{DO[acts[1]]}」，請分開說，各是哪一檔股票", 3, acts)
    if any(len(by.get(k, [])) > 1 for k in ("buy", "sell")):
        return no("有兩筆買賣，請說各是哪一檔股票", 3, acts)
    spent = [t for t in by.get("minus", []) if t.raw.startswith("花")]
    if spent and len(spent) == len(by["minus"]):  # 買一百股花了八千九：是總共多少，不是哪一家扣的
        for t in spent:
            if x := next((x for x in g if x.at >= t.end and x.kind in ("money", "bare")), None):
                g = [Tok(y.kind, y.val, y.raw, y.at, y.end, "total", y.ccy) if y is x else y for y in g]
        by = {}
        for t in g:
            if t not in spent:
                by.setdefault(t.kind, []).append(t)
    extra = [k for k in ("minus", "loan", "cash", "pct", "month", "monthly", "rate", "until", "move", "new") if k in by]
    shares, monies, bares = by.get("shares", []), list(by.get("money", [])), list(by.get("bare", []))
    act = acts[0] if acts else "split" if "ratio" in by else None
    c: dict = {}
    if act is None:
        turn = [t for t in by.get("set", []) if t.raw not in WEAK]
        if not extra and turn and (shares or monies or bares):
            if not shares and not any(t.raw in ("均價", "平均") for t in by.get("price", [])):
                return no(f"{S}要將哪一項改為 {(monies or bares)[0].raw}？均價請說「均價改成」，停損價請說「停損價設為」", 2, acts)
            act = "match"
        elif [t for t in by.get("set", []) if t.raw != "是"] and shares:
            return no(f"{S}是總股數還是再次買進？總股數請說「券商顯示幾股」", 2, acts)
        elif before and before.get("kind") in ("buy", "sell") and not extra and not by.get("led") and not by.get("plus") and shares:
            act = before["kind"]
        elif by.get("led") and not shares:
            return no(f"{S}是現金股利還是股票股利？", 1, acts)
        else:
            return no(f"{S}是買進還是賣出？", 1 if shares or monies else 2, acts)
    if extra:
        return no("有說到金額，但沒說是哪家銀行", 2 + len(extra), acts)
    if any(t.role == "monthly" for t in monies + bares):
        return no("請說是哪一家銀行的信貸月付金", 3, acts)
    if len(by.get("date", [])) > 1:
        return no("有兩個日期，請只說一個", 3, acts)
    if odd := by.get("income", []) + [t for t in by.get("spend", []) if t.raw in ("房租", "生活費", "還了", "刷卡", "提款機")]:
        return no(f"「{odd[0].raw}」是哪一家銀行的？", 2, acts)
    if "ratio" in by and act != "split":
        return no("如果是股票分割，請加上「分割」", 2, acts)
    if by.get("cost") and act not in ("match", "have", "tin"):
        return no(f"{S}不用說成本，{'賣出' if act == 'sell' else ''}每股價格請說「成交價」", 2, acts)
    if by.get("lot"):
        return no("請說每股價格，不是每張價格", 2, acts)
    if act in ("buy", "sell") and (odd := [t for t in by.get("set", []) if t.raw != "是"]):
        return no(f"「{odd[0].raw}」聽不出是{DO[act]}股數還是剩餘股數，請只說{DO[act]}幾股", 2, acts)
    loose = by.get("plus", []) + by.get("add", []) + (by.get("led", []) if act != "div" else []) if act in ("buy", "sell", "div") else []
    if loose := [t for t in loose if act == "buy" or t.raw not in ("入帳", "進帳", "進來", *(("多了", "多", "增加") if act == "div" else ()))]:  # 賣了甲，然後進了乙兩百股：不是又賣了乙
        return no(f"「{loose[0].raw}」是買進股票還是存入銀行？買進請說「買進」", 2, acts)
    if act == "tin" and before and any(t.raw.startswith("轉進") for t in by["tin"]):  # 賣掉甲，轉進乙
        return no(f"{S}是買進還是從其他券商匯入？買進請說「買進」", 2, acts)
    if act == "sell" and "sell" in by and any(t.raw == "均價" and t.at < by["sell"][0].at for t in by.get("price", [])):
        return no(f"{S}的均價是成本還是賣出價？賣出價請說「成交價」", 2, acts)
    if by.get("remove") and act not in ("stop", "watch"):
        return no("語音記帳不能刪除紀錄。記錯了請說「復原剛剛那筆」", 3, acts)
    ccys = {t.ccy for t in monies if t.ccy} | {t.val for t in by.get("ccy", [])}
    if sid and ccys and ccys != {"USD" if us else "TWD"}:
        return no(f"{S}是{'美股，價格請用美元' if us else '台股，價格請用台幣'}", 1, acts)
    if by.get("again"):
        c["again"] = True
    c = {"kind": KIND.get(act, act), "stock": said, **c}
    if by.get("date"):
        c["date" if act not in ("match", "stop", "watch") else "on"] = by["date"][0].val

    # 一股八十九塊：已經說過幾股了，這個「一股」是每股
    if len(shares) > 1:
        each = [t for t in shares if t.val == 1 and t.role != "lots" and any(m.at >= t.end and m.at - t.end <= 2 for m in monies + bares)]
        if len(each) == 1:
            shares = [t for t in shares if t is not each[0]]
    if len(shares) > 1:
        return no(f"有兩個股數：{'、'.join(t.raw for t in shares)}，請只說一個", 3, acts)
    n = count(shares[0], us, said) if shares else None

    if act in ("buy", "sell"):
        if act == "sell" and "sell" in by and by["sell"][0].val == "all":
            if n is None:
                if not w.held.get(sid or ""):
                    return no(f"持股中沒有 {S.strip()}，請說賣出幾股", 1, acts)
                n, c["all"] = w.held[sid], True
        total = [t for t in monies + bares if t.role == "total"]
        price = [t for t in monies + bares if t.role != "total"]
        if n is None and len(price) >= 1 and (loose := [t for t in price if t.kind == "bare" and t.role != "price"]) and (len(price) == 2 or len(price) == 1):
            if len(price) == 2 or not monies:
                return no(f"「{loose[0].raw}」請加上單位「股」或「張」", 1, acts)
        if n and n > 1 and len(price) == 2:  # 說了一股多少，又說了一共多少
            a, b = sorted(price, key=lambda t: t.val)
            if abs(a.val * n / b.val - 1) <= 0.02 if b.val else False:
                price, total = [a], total + [b]
        if len(price) > 1:
            return no(f"有兩個價格：{'、'.join(t.raw for t in price)}，請只說一個", 3, acts)
        if n is None:
            return no(f"{S}請說{DO[act]}的股數", 1, acts)
        if not price:
            return no(f"{S}請說每股成交價" + ("（總金額會自動計算）" if total else ""), 1, acts)
        if total and (len(total) > 1 or abs(price[0].val * n / total[0].val - 1) > 0.02 if total[0].val else True):
            return no(f"每股 {whole(price[0].val)} × {n:,} 股與總金額 {whole(total[0].val):,} 不符，請確認數字", 2, acts)
        if price[0].role == "used" and n > 1 and not total:
            return no(f"「{price[0].raw}」是每股價格還是總金額？每股價格請說「成交價」", 1, acts)
        if not price[0].val:
            return no("成交價不可為 0", 1, acts)
        return Made({**c, "shares": n, "price": whole(price[0].val)}, acts=tuple(acts))

    if len(monies + bares) > 1 or any(t.role == "total" for t in monies) and act != "div":
        return no(f"有兩個金額：{'、'.join(t.raw for t in monies + bares)}，請只說一個", 3, acts)
    one = (monies + bares or [None])[0]
    if act in ("match", "have", "tin"):
        if one is not None and one.kind == "bare" and one.role != "price":
            return no(f"「{one.raw}」是股數還是均價？股數請加「股」，均價請說「均價」", 1, acts)
        if act != "match" and n is None:
            return no(f"{S}請說{DO[act]}的股數", 1, acts)
        if n is None and one is None:
            return no(f"{S}請說股數或均價", 1, acts)
        return Made({**c, **({"shares": n} if n else {}), **({"price": whole(one.val)} if one else {})}, acts=tuple(acts))
    if act in ("div", "sdiv", "tin", "have") and (odd := [t for t in by.get("set", []) if t.raw not in WEAK] + [t for t in by.get("plus", []) if t.raw in ("多了", "多", "增加")]):
        return no(f"含有「{odd[0].raw}」，語音記帳不能修改已有的紀錄。請先說「復原剛剛那筆」，再重新說一次", 2, acts)
    if act == "div":
        if n is not None or by.get("price") or one is not None and not by.get("total") and one.val < (2 if us else 20):
            return no(f"{S}請說現金股利總額，不是每股股利", 1, acts)
        if one is None:  # 配息進甲銀行三千：金額在銀行那邊
            return Made({**c, "amount": None}, acts=tuple(acts))
        return Made({**c, "amount": whole(one.val)}, acts=tuple(acts))
    if act == "sdiv":
        if one is not None:
            return no("股票股利請說配發幾股", 1, acts)
        return Made({**c, "shares": n}, acts=tuple(acts)) if n else no(f"{S}請說配發幾股", 1, acts)
    if act == "split":
        ratio = by.get("ratio", [])
        if one is not None or len(ratio) > 1 or bool(ratio) == (n is not None):
            return no(f"{S}股票分割請說「一股變幾股」或「分割後一共幾股」", 1, acts)
        return Made({**c, **({"ratio": whole(ratio[0].val)} if ratio else {"shares": n})}, acts=tuple(acts))
    if act == "stop":
        if n is not None:
            return no("停損價請說多少錢，不是幾股", 1, acts)
        if bool(one) == bool(by.get("remove")):
            return no(f"{S}請說停損價多少；要刪除請說「刪除停損價」", 1, acts)
        return Made({**c, **({"price": whole(one.val)} if one else {"remove": True})}, acts=tuple(acts))
    if n is not None or one is not None:
        return no("加入自選股不用說股數和金額", 2, acts)
    adds = by.get("add") or by.get("plus") or by.get("tin")
    if bool(adds) == bool(by.get("remove")):
        return no(f"{S}是要加入自選股還是移除？", 1, acts)
    return Made({**c, **({"list": by["list"][0].val} if by.get("list") else {}), **({"remove": True} if by.get("remove") else {})}, acts=tuple(acts))


def bank_group(g: list[Tok], w: World) -> Made:
    by: dict[str, list[Tok]] = {}
    for t in g:
        by.setdefault(t.kind, []).append(t)
    bank = str(by["bank"][0].val).strip()
    B = spaced(bank)  # noqa: N806
    for k in ("buy", "sell", "match", "div", "sdiv", "split", "stop", "watch", "ratio"):
        if k in by:
            return no(f"「{by['bank'][0].raw}」是銀行，股票請用全名或代號", 2, [k])
    if "shares" in by:
        return no(f"{B}後面有股數，銀行請說金額", 3)
    if len(by.get("date", [])) > 1:
        return no("有兩個日期，請只說一個", 3)
    nums = by.get("money", []) + by.get("bare", [])
    if any(k in by for k in ("price", "cost", "lot", "total")):
        return no(f"{B}後面有「{next(by[k][0].raw for k in ('price', 'cost', 'lot', 'total') if k in by)}」，請分開說", 2)
    on = {"on": by["date"][0].val} if by.get("date") else {}
    if "loan" in by:
        if by.get("minus") or by.get("plus") or by.get("move"):
            return no(f"{B}的信貸請說「貸款餘額多少」，不用說還了多少", 2)
        c: dict = {"kind": "loan", "bank": bank}
        if len(left := [t for t in nums if t.role != "monthly"]) and "pct" in by and "rate" in by and left[0].val < 20:
            return no(f"{B}的信貸有兩個利率，請只說更新後的利率", 2)
        monthly = [t for t in nums if t.role == "monthly"]
        if "monthly" in by and not monthly:
            return no(f"{B}的信貸請說月付金多少", 1)
        left = [t for t in nums if t.role != "monthly"]
        if len(left) > 1 or len(monthly) > 1 or len(by.get("pct", [])) > 1 or len(by.get("month", [])) > 1:
            return no(f"{B}的信貸數字重複，每項請只說一次", 3)
        if left and left[0].role != "set":
            return no(f"{B}的信貸「{left[0].raw}」是什麼金額？請說「貸款餘額 {left[0].raw}」或「月付金 {left[0].raw}」", 1)
        for k, xs in (("amount", left), ("monthly", monthly), ("rate", by.get("pct", [])), ("end", by.get("month", []))):
            if xs:
                c[k] = whole(xs[0].val) if k != "end" else xs[0].val
        if by.get("new"):
            c["new"] = True
        if by.get("remove"):
            return Made({**c, **on, "remove": True}) if len(c) == 2 else no("刪除和修改請分開說", 2)
        return Made({**c, **on}) if len(c) > 2 + ("new" in c) else no(f"{B}的信貸請說「貸款餘額多少」", 1)
    if any(k in by for k in ("pct", "month", "monthly", "rate", "until")):
        return no(f"{B}的利率、月付金，請說「{B}信貸」", 2)
    c = {"kind": "cash", "bank": bank, **on}
    fresh = any(t.raw == "新增" for t in by.get("add", [])) and flat(bank) not in {flat(x) for x in w.banks}  # 新增丁丁銀行現金二十萬：是新的一家，不是多了二十萬
    way = {k for k in ("minus", "plus", "move", "tin") if k in by} | ({"plus"} if by.get("add") and nums and not fresh else set())
    way = {"plus" if k == "tin" else k for k in way}
    if any(t.kind == "led" and t.raw != "收到" for t in g) and not way:
        kinds = {t.raw for t in by["led"]}
        if "income" in by:
            way = {"plus"}
        elif "領到" in kinds or "拿到" in kinds:
            return no(f"{B}是存入還是領出？請說「存入」或「領出」", 1)
        way = way or {"minus"}
    elif by.get("led") and not way:
        way = {"plus"}
    if "new" in by or fresh:
        c["new"] = True
    ccys = {t.ccy for t in nums if t.ccy} | {t.val for t in by.get("ccy", [])}
    if len(ccys) > 1:
        return no(f"{B}同時有台幣和美元，請分開說", 3)
    if ccys:
        c["ccy"] = ccys.pop()
    if by.get("paid"):
        c["paid"] = True
    if by.get("again"):
        c["again"] = True
    if len(way) > 1:
        return no(f"{B}是存入還是領出？", 3)
    if len(nums) > 1:
        return no(f"{B}有兩個金額：{'、'.join(t.raw for t in nums)}，請只說一個", 3)
    if by.get("remove"):
        return Made({**c, "remove": True}) if not nums and not way else no("刪除和修改金額請分開說", 2)
    if not way and (odd := by.get("income", []) + by.get("spend", [])):
        return no(f"{B}「{odd[0].raw}」是存入還是領出？請說「存入」或「領出」多少", 2)
    if way == {"move"}:
        return no("請說從哪家轉到哪家，例如「甲銀行轉帳五千到乙銀行」", 1)
    if way and "set" in by:
        if any(t.raw not in ("是", "有") for t in by["set"]) or any(t.at > v.at for t in by["set"] for k in ("minus", "plus", "tin", "add") for v in by.get(k, []) if nums and t.at < nums[0].at):  # 甲銀行進帳後有五萬：是剩五萬
            return no(f"{B}請說「改成」多少，或「增加」「減少」多少", 2)
    if way:
        sign = -1 if way == {"minus"} else 1
        if not nums:
            return Made({**c, "delta": None, "sign": sign})
        return Made({**c, "delta": whole(nums[0].val) * sign}) if nums[0].val else no("金額不可為 0", 1)
    if not nums:
        return no(f"{B}的現金請說「改成」多少", 1 if "set" in by or "cash" in by else 2)
    if "set" not in by and any(t.raw == "存款" for t in by.get("cash", [])):
        return no(f"{B}「存款」是存入金額還是目前餘額？請說「存入」或「改成」", 2)
    if "set" in by or "cash" in by or "new" in by or fresh or "have" in by:
        return Made({**c, "amount": whole(nums[0].val)})
    return no(f"{bank}「{nums[0].raw}」是目前餘額還是增減金額？請說「改成」「存入」或「領出」", 1)


# ---------- 所有切法都試一遍 ----------

def moves(toks: list[Tok]) -> list[Tok]:
    """甲銀行轉五千到乙銀行：變成甲扣五千、乙進五千。"""
    k = 0
    while k < len(toks):
        if toks[k].kind == "bank":
            j = k + 1
            while j < len(toks) and toks[j].kind in ("move", "money", "bare", "cash", "minus", "plus", "led", "tin", "ccy"):
                j += 1
            mid = toks[k + 1:j]
            nums = [t for t in mid if t.kind in ("money", "bare")]
            tail = j + 1
            own = nums and tail < len(toks) and toks[tail].kind in ("money", "bare")  # 甲扣五千、進乙三千：各有各的金額，不是轉帳
            kinds = {t.kind for t in mid}
            stop = next((x for x, t in enumerate(mid) if t.pause and x), None)
            if stop and "move" not in {t.kind for t in mid[:stop]} and not any(t.kind in ("money", "bare") for t in mid[:stop]) and any(t.kind in ("buy", "sell", "div") for t in toks[:k]):
                k += 1  # 買了…，甲銀行扣，存五千到乙銀行：扣的是買的錢，不是轉帳
                continue
            if j < len(toks) and toks[j].kind == "bank" and not own and (kinds & {"move"} or kinds & {"minus", "led"} and kinds & {"plus", "tin"}):
                if not nums and tail < len(toks) and toks[tail].kind in ("money", "bare"):
                    nums, tail = [toks[tail]], tail + 1
                if not nums and k and toks[k - 1].kind in ("money", "bare") and (k == 1 or toks[k - 1].pause):  # 把五萬從甲銀行轉到乙銀行
                    nums = [toks[k - 1]]
                    toks, k, j, tail = toks[:k - 1] + toks[k:], k - 1, j - 1, tail - 1
                if len(nums) != 1:
                    raise Unclear("請說轉帳金額，例如「甲銀行轉帳五千到乙銀行」")
                if "move" not in kinds and any(t.kind in ("buy", "sell", "div") for t in toks[:k]) and (not toks[k].pause or len(mid) > 1 and {mid[0].kind, mid[1].kind} <= {"minus", "led", "plus", "tin"}):
                    raise Unclear(f"{spaced(str(toks[k].val))}的金額是買賣的錢還是轉到{toks[j].val}？請分開說，轉帳請說「轉帳」")  # 買了…甲銀行扣存五千到乙銀行
                a, b, n = toks[k], toks[j], replace(nums[0])
                way = [t.kind for t in mid if t.kind in ("move", "minus", "led", "plus", "tin")]
                if way[0] in ("plus", "tin") and way[-1] in ("minus", "led"):  # 甲銀行存五千扣乙銀行：錢是從乙到甲
                    a, b = b, a
                coin = [t for t in mid if t.kind == "ccy"] + ([toks[k - 1]] if k and toks[k - 1].kind == "ccy" else [])
                while tail < len(toks) and toks[tail].kind in ("cash", "ccy") and not toks[tail].pause:  # 轉五千到乙銀行現金
                    coin += [toks[tail]] if toks[tail].kind == "ccy" else []
                    tail += 1
                if len({t.val for t in coin} | {n.ccy or (coin[0].val if coin else None)}) > 1:
                    raise Unclear("台幣和美元換匯，請分開說兩家銀行的金額")
                n.ccy = n.ccy or next((t.val for t in coin), None)
                verb = lambda kind, t: Tok(kind, None, "", t.end, t.end)  # noqa: E731
                again = lambda: Tok(n.kind, n.val, n.raw, n.at, n.end, "", n.ccy)  # noqa: E731
                out = toks[:k] + [a, verb("minus", a), again(), Tok("wall", None, "", b.at, b.at), b, verb("plus", b), again(), Tok("wall", None, "", b.end, b.end)] + toks[tail:]
                return out[:k + 8] + moves(out[k + 8:])
        k += 1
    return toks


def groups(toks: list[Tok], w: World) -> list[Made]:
    """每一組剛好有一檔股票或一家銀行。兩個之間的字要分給前面還是後面，全部試，挑說得通的；有兩種說得通就不猜。"""
    heads = [k for k, t in enumerate(toks) if t.kind in ("stock", "bank")]
    if len(heads) > MAX:
        raise Unclear(f"一次最多 {MAX} 項，請分幾次說")
    n = len(toks)
    memo: dict = {}

    def make(a: int, b: int, before: tuple | None) -> Made:
        key = (a, b, before)
        if key not in memo:
            g = [t for t in toks[a:b] if t.kind != "wall"]
            head = next(t for t in g if t.kind in ("stock", "bank"))
            prev = dict(before) if before else None
            opts = [stock_group(g, w, prev) if head.kind == "stock" else bank_group(g, w)]
            if head.kind == "stock" and head.role == "bankish" or head.kind == "bank" and head.role == "both":  # 彰銀：是股票也是銀行，看動作
                other = [Tok("bank" if t is head and head.kind == "stock" else "stock" if t is head else t.kind, t.val if t is not head else t.raw, t.raw, t.at, t.end, t.role if t is not head else "", t.ccy) for t in g]
                opts.append(bank_group(other, w) if head.kind == "stock" else stock_group(other, w, prev))
            memo[key] = min(opts, key=lambda m: m.bad)
        return memo[key]

    def cost(a: int, b: int, last: bool) -> float:
        """說得通的切法不只一種時，哪一種比較像人說的話：日期通常在前面、句號不會在一件事中間。"""
        x = 0.0
        g = toks[a:b]
        # 日期夾在兩件事中間：前面沒停、後面停了（…八十九塊昨天，買了…）是前一件的，其他算後一件的
        mine = lambda k: k + 1 < n and PAUSE[toks[k + 1].pause] > PAUSE[toks[k].pause]  # noqa: E731
        if not last and len(g) > 1 and g[-1].kind == "date" and not mine(b - 1):
            x += 0.2
        if a and g[0].kind == "date" and mine(a):
            x += 0.2
        if any(t.pause == "stop" for t in g[1:]):  # 一件事不會跨過句號
            x += 0.4
        if any(t.kind in LABELS for t in g[-1:]):
            x += 0.2
        return x

    best: dict[tuple[int, int, tuple | None], tuple[float, list[Made], bool]] = {}

    def go(h: int, start: int, before: tuple | None) -> tuple[float, list[Made], bool]:
        """從第 h 個主詞、第 start 個字開始。回傳（多不通, 每一組, 是不是有別種一樣通的）。"""
        key = (h, start, before)
        if key in best:
            return best[key]
        found: list[tuple[float, list[Made], bool]] = []
        last = h == len(heads) - 1
        for end in ([n] if last else range(heads[h] + 1, heads[h + 1] + 1)):
            if any(t.kind == "wall" for t in toks[start:end - 1]) or not last and any(t.kind == "wall" for t in toks[end:heads[h + 1]]):
                continue
            m = make(start, end, before)
            if start and toks[start].kind in ("money", "bare") and not toks[start].pause and toks[start - 1].kind in ("minus", "plus", "move", "led"):
                m = no("請分開說，一次說一筆", 3)  # 甲銀行扣三千，買了台積電三股：三千是銀行的，不是一股的價錢
            cut = next((k for k in range(heads[h], start, -1) if toks[k].pause in ("stop", "and")), start) if start else 0
            if any(t.kind in ("money", "bare", "shares", "pct", *LABELS) for t in toks[start:cut]):  # 句號、「然後」前面的數字是前一件的
                m = no("請分開說，一次說一筆", 3)
            c = m.change
            here = m.bad * 10 + cost(start, end, last) + (0.6 if c and c.get("amount", 0) is None else 0.5 if c and c.get("sign") else 0)  # 有說金額的切法先
            nxt = tuple(sorted((k, v) for k, v in c.items() if k in ("kind", "date"))) if c and c["kind"] in ("buy", "sell") else before if c and c["kind"] in ("cash",) else None
            if last:
                found.append((here, [m], False))
            else:
                rest = go(h + 1, end, nxt)
                found.append((here + rest[0], [m, *rest[1]], rest[2]))
        if not found:  # 轉帳那兩家後面還有別的字
            return 1e3, [no("轉帳請單獨說，例如「甲銀行轉帳五千到乙銀行」", 100)], False
        found.sort(key=lambda x: x[0])
        same = [x for x in found if x[0] <= found[0][0] + 1e-9]
        differ = any([m.change for m in x[1]] != [m.change for m in same[0][1]] for x in same[1:])
        best[key] = (found[0][0], found[0][1], differ or found[0][2])
        return best[key]

    _, made, unsure = go(0, 0, None)
    if unsure and all(m.bad == 0 for m in made):
        raise Unclear("聽不出是哪個意思，請一次說一筆")
    return made


def toks_end(toks: list[Tok]) -> bool:
    """整句最後說的是日期（…四十塊昨天）。"""
    real = [t for t in toks if t.kind not in ("fill", "stopmark")]
    return bool(real) and real[-1].kind == "date"


DATED = ("buy", "sell", "cash_dividend", "stock_dividend", "transfer_in")


def fill_dates(changes: list[dict], on: list[str | None], today: str, last: bool = False) -> list[tuple[int, str]]:
    """「昨天買了甲，又買了乙」：後面沒說日期的跟前面一樣，而且說出來。日期只掛在銀行那項、買賣又沒說的，前面的照用，後面的要問。"""
    notes, cur = [], None
    said = [c.get("date") for c in changes]
    for k, c in enumerate(changes):
        cur = c.get("date") or on[k] or cur
        if c["kind"] in DATED and not c.get("date") and cur:
            c["date"] = cur
            if cur != today:
                notes.append((k, f"沒說日期，和前一筆一樣是 {int(cur[5:7])}/{int(cur[8:])}"))
    for k, d in enumerate(on):  # 日期落在銀行那項，前面的買賣是跟著更前面算的：可能其實是在說那筆買賣
        if d and any(changes[j]["kind"] in DATED and not said[j] and changes[j].get("date") not in (None, d) for j in range(k)):
            raise Unclear("聽不出日期是哪一筆的，請把日期放在買賣前面")
    if (n := [k for k, c in enumerate(changes) if c["kind"] in DATED]) and len(n) > 1 and changes[n[-1]].get("date") not in (None, today) and last \
            and not any(changes[k].get("date") for k in n[:-1]):
        raise Unclear("這個日期是每一筆都一樣，還是只有最後一筆？都一樣的話，請先說日期")
    lone = [k for k, c in enumerate(changes) if c["kind"] in DATED and not c.get("date")]
    if any(on[k] and on[k] != today and any(j < k for j in lone) for k in range(len(changes))):
        raise Unclear("聽不出日期是哪一筆的，請把日期放在買賣前面")
    return notes


def fill_cash(changes: list[dict], w: World) -> list[tuple[int, str]]:
    """「甲銀行扣」沒說多少：這句剛好有買賣或配息，就照那幾筆算。方向相反、對不起來就不記。"""
    notes: list[tuple[int, str]] = []
    for c in changes:
        if c.pop("all", None) and sum(sid_of(w, x.get("stock") or "") == sid_of(w, c["stock"]) for x in changes) > 1:
            raise Unclear(f"{spaced(c['stock'])}前面已經有別筆交易，「全部」請改說幾股")
    trades = [c for c in changes if c["kind"] in ("buy", "sell", "cash_dividend")]
    worth = lambda c: c["amount"] if c["kind"] == "cash_dividend" else c["shares"] * c["price"]  # noqa: E731
    out = lambda c: -1 if c["kind"] == "buy" else 1  # noqa: E731
    cash = [c for c in changes if c["kind"] == "cash" and "delta" in c]
    if len(cash) == 2 and not trades and sum(c["delta"] is None for c in cash) == 1:  # 從甲領五千存到乙：同一筆錢
        a, b = sorted(cash, key=lambda c: c["delta"] is None)
        if b["sign"] * a["delta"] < 0:
            b["delta"] = -a["delta"]
            b.setdefault("ccy", a.get("ccy")) if a.get("ccy") else None
    for x in trades:  # 0050 配息進甲銀行三千：金額說在銀行那邊
        if x["kind"] == "cash_dividend" and x["amount"] is None:
            if len(trades) > 1 or len(cash) != 1 or not cash[0]["delta"] or cash[0]["delta"] < 0:
                raise Unclear(f"{spaced(x['stock'])}請說現金股利總額")
            x["amount"] = cash[0]["delta"]
    for x in trades:  # 把總價說成單價：銀行扣的剛好等於「一股」的價錢，或差 10 倍、100 倍
        if x["kind"] == "cash_dividend" or x["shares"] == 1 or len(cash) != 1 or not cash[0]["delta"] or len(trades) > 1:
            continue
        paid, one, all_ = abs(cash[0]["delta"]), x["price"], worth(x)
        if abs(paid / one - 1) <= 0.02 or any(abs(paid / all_ / f - 1) <= 0.02 for f in (0.001, 0.01, 0.1, 10, 100, 1000)):
            raise Unclear(f"每股 {one:,} × {x['shares']:,} 股為 {whole(round(all_, 2)):,}，與銀行金額 {whole(paid):,} 不符，請確認數字")
        if is_us(sid_of(w, x["stock"])) and "ccy" not in cash[0] and abs(paid / all_ - 1) <= 0.05:
            cash[0]["ccy"] = "USD"  # 美股 540 美元、銀行也扣 540：是美元
    for k, c in enumerate(changes):
        if c["kind"] != "cash":
            continue
        sign = c.pop("sign", None)
        if "delta" in c and c["delta"] is None:
            if not trades:
                raise Unclear(f"{c['bank']} 請說{'扣款' if sign < 0 else '入帳'}金額")
            near = [x for x in changes[max((j + 1 for j in range(k) if changes[j]["kind"] == "cash"), default=0):k] if x in trades]  # 前一家之後說的那幾筆
            if sum(x["kind"] == "cash" and ("delta" in x) for x in changes) > 1:
                if not near:
                    raise Unclear(f"{spaced(c['bank'])}{'扣款' if sign < 0 else '入帳'}沒說金額，請說每家銀行各多少")
                after = [j for j in range(k + 1, len(changes)) if changes[j] in trades]
                if after and not any(x["kind"] == "cash" for x in changes[after[-1]:]):
                    raise Unclear(f"{spaced(c['bank'])}聽不出是哪一筆交易的錢，請說金額，或分開說")
                mine = near
            else:
                mine = trades
            if len(mine) > 1 and len({x["kind"] == "cash_dividend" for x in mine}) > 1:
                raise Unclear(f"{spaced(c['bank'])}聽不出是哪一筆交易的錢，請說金額，或分開說")
            if {out(x) for x in mine} != {sign}:
                raise Unclear("扣款和入帳相反了：買進是扣款，賣出、現金股利是入帳。請再說一次")
            us = {is_us(sid_of(w, x["stock"])) for x in mine}
            if len(us) > 1:
                raise Unclear("同時有台股和美股，請說每家銀行的金額")
            if mine is trades and len(trades) > 1 and any(x["kind"] in ("buy", "sell", "cash_dividend") for x in changes[k + 1:]):
                raise Unclear(f"{spaced(c['bank'])}聽不出是哪一筆交易的錢，請說金額，或分開說")
            c["delta"] = whole(round(sign * sum(worth(x) for x in mine), 2))
            if us == {True}:
                c.setdefault("ccy", "USD")
            if any(x["kind"] != "cash_dividend" for x in mine):
                notes.append((k, ("這幾筆加起來，" if len(mine) > 1 else "") + "依成交價計算，未含手續費和稅金"))
        elif c.get("delta") and not any(x.get("delta") == -c["delta"] for x in changes if x["kind"] == "cash") and any(abs(abs(c["delta"]) / worth(x) - 1) <= 0.02 and (c["delta"] > 0) != (out(x) > 0) for x in trades if worth(x)):
            raise Unclear("扣款和入帳相反了：買進是扣款，賣出、現金股利是入帳。請再說一次")
    return notes


def understand(toks: list[Tok], w: World) -> tuple[list[Made], list[str]]:
    lost = [t.raw for t in toks if t.kind == "what"]
    aside = [t.raw for t in toks if t.kind == "aside"]
    toks = moves([t for t in toks if t.kind not in ("what", "aside", "alldate")])
    if not any(t.kind in ("stock", "bank") for t in toks):
        kinds = {t.kind for t in toks}
        odd = next((t for t in toks if t.kind == "shares" and re.fullmatch(r"\d{4,}\s*股", t.raw)), None)
        if odd and kinds & {"buy", "sell", "tin", "have"}:
            raise Unclear(f"沒說是哪一檔股票。「{odd.raw}」如果是代號接著股數，請在代號後停頓，再說一次")
        if kinds & {*STOCK_ACTS, "shares"}:
            raise Unclear("沒說是哪一檔股票，請說代號" + (f"（無法辨識「{'」「'.join(lost)}」）" if lost else ""))
        if kinds & {"minus", "plus", "led", "cash", "loan", "move", "set"} and kinds & {"money", "bare"}:
            raise Unclear("沒說是哪家銀行")
        raise Unclear("聽不懂，請照這樣說：「買進 0050 一百股，成交價八十九元」")
    if lost:
        raise Unclear(f"無法辨識「{'」「'.join(lost)}」，請換個說法再說一次")
    for k, t in enumerate(toks[1:-1], 1):
        if t.role == "joined" and toks[k + 1].kind in ("stock", "buy", "sell") and not toks[k + 1].pause and any(x.kind == "stock" for x in toks[:k]) and any(x.kind == "stock" for x in toks[k + 1:]):
            raise Unclear(f"「{t.raw}」聽不出是哪一檔股票的，請一次說一筆")
    made = groups(toks, w)
    # 日期夾在兩筆中間，前後都沒停，前一筆又沒說日期：不知道是誰的
    trade = ("buy", "sell", "div", "sdiv", "tin")
    for k, t in enumerate(toks):
        if t.kind == "date" and t.val != w.today.isoformat() and 0 < k < len(toks) - 1 and t.pause == toks[k + 1].pause and any(x.kind in trade for x in toks[:k]) and any(x.kind in trade for x in toks[k + 1:]) \
                and not any(x.kind == "date" for x in toks[:k]) and any(x.kind in ("shares", "money", "bare") for x in toks[:k]) and any(x.kind == "stock" or x.role == "both" for x in toks[k + 1:]):
            raise Unclear(f"「{t.raw}」聽不出是哪一筆的日期，請把日期放在每一筆的最前面")
    wrong = [m.why for m in made if m.bad]
    if wrong:
        raise Unclear("；".join(dict.fromkeys(wrong)))
    return made, aside


def hear(text: str, w: World) -> dict:
    """回傳 {"changes": [...], "notes": [(第幾項, 要說的話)]}，或 {"undo": 第幾筆或 None}。聽不懂就丟 Unclear。"""
    s = tidy(text)
    if not s:
        raise Unclear("沒有收到內容，請再說一次")
    if (u := undo_of(s)) is not None:
        return u
    plain = s  # 名字裡的字不算在講什麼
    for x in sorted((x for x in (*w.names, *w.banks, *w.lists) if len(x) >= 2 and x in s), key=len, reverse=True):
        plain = plain.replace(x, "□")
    for pattern, why in HOLD:
        if re.search(pattern, plain):
            raise Unclear(why)
    lex = Lexer(s, w)
    lex.run()
    maybe = sum(t.kind == "maybe" for t in lex.out)
    if maybe > 6:
        raise Unclear("一次說太多了，請分幾次說")
    got: list[tuple[list[Made], list[str]]] = []
    first: Unclear | None = None
    both = (False, True) if any(t.raw == "匯入" for t in lex.out) else (False,)
    for stock_in, codes in product(both, [*product((True, False), repeat=maybe)]):
        if stock_in and got:
            break
        try:
            one = understand(lex.read(codes, stock_in), w)
        except Unclear as err:
            first = err if stock_in and lex.stock_in else first or err  # 當成轉入試過的：說轉入少了什麼
            continue
        if all([m.change for m in one[0]] != [m.change for m in x[0]] for x in got):
            got.append(one)
    if not got:
        raise first or Unclear("聽不懂，請換個說法再說一次")
    if len(got) > 1:
        if maybe:
            raise Unclear(f"「{'」「'.join(t.raw for t in lex.out if t.kind == 'maybe')}」是代號還是價格？價格請加「元」再說一次")
        raise Unclear("聽不出是哪個意思，請一次說一筆")
    made, aside = got[0]
    changes = [dict(m.change) for m in made]
    changes = [{k: v for k, v in c.items() if v is not None or k in ("delta", "amount")} for c in changes]
    every = next((t.val for t in lex.out if t.kind == "alldate"), None)
    if every and any(c.get("date") for c in changes):
        raise Unclear("有兩個日期，請只說一個")
    on = [c.pop("on", None) for c in changes]  # 日期說在銀行、停損那些不記日期的前面：可能是在說那筆買賣
    for c in changes:
        if every and c["kind"] in DATED:
            c["date"] = every
    notes = fill_dates(changes, on, w.today.isoformat(), bool(toks_end(lex.out)))
    notes += fill_cash(changes, w)
    notes += [(0, x) for x in lex.notes]
    if aside:
        notes.append((0, f"「{'」「'.join(aside)}」的現金未修改。要扣款請說「{aside[0]}扣」"))
    return {"changes": changes, "notes": notes}
