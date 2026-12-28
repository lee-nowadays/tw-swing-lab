"""在網站上講的一句話聽成什麼（hear.py）：不碰資料庫。股票、銀行、數字都是編的例子。"""

import random
from datetime import date

import pytest

from twswing.web import hear

NAMES = {"元大台灣50": "0050", "元大台灣50正2": "00631L", "台積電": "2330", "台泥": "1101", "南亞": "1303", "南亞科": "2408", "彰銀": "2801", "國泰金": "2882",
         "元大高股息": "0056", "主動統一台股增長": "00981A", "統一": "1216", "大量": "3167", "益航": "2601", "一零四": "3130", "六福": "2705", "三商": "2905",
         "輝達": "NVDA", "王道銀行": "2897", "第一金": "2892", "全新": "2455"}
W = hear.World(today=date(2026, 12, 28), names=NAMES, codes={*NAMES.values(), "TQQQ", "F"}, held={"0050": 1200, "00631L": 3000, "TQQQ": 10},
               banks=["甲銀行", "乙銀行", "丙銀行", "國泰世華", "中國信託"], lists=["我的自選", "長期"])


def ok(text):
    r = hear.hear(text, W)
    return r["changes"] if "changes" in r else r


def buy(stock="0050", shares=100, price=89, **kw):
    return {"kind": "buy", "stock": stock, "shares": shares, "price": price, **kw}


def cash(bank="甲銀行", **kw):
    return {"kind": "cash", "bank": bank, **kw}


SAID = [
    # 買賣：國字、阿拉伯數字、有沒有逗號、順序怎麼排都一樣
    ("買了 0050 一百股，八十九塊", [buy()]),
    ("買了0050一百股八十九塊", [buy()]),
    ("買了0050 100股 89塊", [buy()]),
    ("買了0050,100股,89塊", [buy()]),
    ("89塊買了0050一百股", [buy()]),
    ("買了一百股的0050每股八十九塊五", [buy(price=89.5)]),
    ("買进0050 100股 @89.5", [buy(price=89.5)]),
    ("买了0050一百股89块", [buy()]),
    ("買了0050一百古八十九快", [buy()]),  # 語音輸入的同音字
    ("今天買五零一股八十九塊", [buy("五零", 1, date="2026-12-28")]),
    ("今天買五零一百股，八十九塊，甲銀行扣八千九", [buy("五零", date="2026-12-28"), cash(delta=-8900)]),
    ("今天買五零一百股八十九塊甲銀行扣八千九", [buy("五零", date="2026-12-28"), cash(delta=-8900)]),
    ("買五零十股八十九塊", [buy("五零", 10)]),
    ("買了五十一百股八十九塊", [buy("五十")]),
    ("買了50 100股 89塊", [buy("50")]),
    ("買了零零六三一L三百股四十塊", [buy("00631L", 300, 40)]),
    ("買00631 l 三百股 40.25", [buy("00631L", 300, 40.25)]),
    ("昨天賣掉 00981A 兩百股，十五塊二", [{**buy("00981A", 200, 15.2, date="2026-12-27"), "kind": "sell"}]),
    ("買00981A200股15塊2", [buy("00981A", 200, 15.2)]),
    ("買進台積電 2 張 1050", [buy("台積電", 2000, 1050)]),
    ("買進台積電 2 張 1101", [buy("台積電", 2000, 1101)]),  # 1101 也是台泥的代號，放在這裡是價錢
    ("買了2330一張1000塊、1101兩張40塊", [buy("2330", 1000, 1000), buy("1101", 2000, 40)]),
    ("買0050一張一股八十九塊", [buy(shares=1000)]),
    ("買了0050 1張350股 89.5", [buy(shares=1350, price=89.5)]),
    ("買0050一張又五十股一股八十九塊", [buy(shares=1050)]),
    ("買台泥兩張半 40塊", [buy("台泥", 2500, 40)]),
    ("買了T Q Q Q 10股 80美元", [buy("TQQQ", 10, 80)]),
    ("買了F 10股 8塊半", [buy("F", 10, 8.5)]),
    ("0050全部賣掉90塊", [{**buy(shares=1200, price=90), "kind": "sell"}]),
    ("出清正二 四十塊", [{**buy("正二", 3000, 40), "kind": "sell"}]),
    ("買0050一百股八十九塊花了八千九", [buy()]),
    ("買了彰銀一張18塊", [buy("彰銀", 1000, 18)]),
    ("買了王道銀行一張18塊", [buy("王道銀行", 1000, 18)]),
    ("買了一零四一百股兩百塊", [buy("一零四", 100, 200)]),
    ("買了大量一張五十塊", [buy("大量", 1000, 50)]),
    ("賣掉0050七股十五塊二12月24號賣出00631L一張八十九塊五", [{**buy(shares=7, price=15.2), "kind": "sell"}, {**buy("00631L", 1000, 89.5, date="2026-12-24"), "kind": "sell"}]),
    ("賣掉0050七股十五塊昨天。00631L賣出一張八十九塊", [{**buy(shares=7, price=15, date="2026-12-27"), "kind": "sell"}, {**buy("00631L", 1000), "kind": "sell"}]),
    ("買了0050一百股89塊昨天賣了2330一張1000塊", [buy(), {**buy("2330", 1000, 1000, date="2026-12-27"), "kind": "sell"}]),
    ("買了 0050 一百股 89塊 又買了 0050 兩百股 90塊", [buy(), buy(shares=200, price=90)]),
    # 錢沒說多少，這句剛好有買賣：照那幾筆算
    ("買了0050一百股89塊從乙銀行扣", [buy(), cash("乙銀行", delta=-8900)]),
    ("賣0050一百股90塊甲銀行入帳", [{**buy(price=90), "kind": "sell"}, cash(delta=9000)]),
    ("買輝達3股180塊國泰扣", [buy("輝達", 3, 180), cash("國泰", delta=-540, ccy="USD")]),
    ("0050配息三千塊進甲銀行", [{"kind": "cash_dividend", "stock": "0050", "amount": 3000}, cash(delta=3000)]),
    # 日期
    ("12/25買了0050 100股 89塊", [buy(date="2026-12-25")]),
    ("十二月二十五號買了0050 100股 89塊", [buy(date="2026-12-25")]),
    ("25號買0050一百股八十九塊", [buy(date="2026-12-25")]),
    ("週五買了0050一百股89塊", [buy(date="2026-12-25")]),
    ("上個月25號買0050一百股89塊", [buy(date="2026-11-25")]),
    ("2026年12月24日買0050一百股89塊", [buy(date="2026-12-24")]),
    # 其他持倉
    ("0050 照券商改成一千兩百股，均價七十五塊三", [{"kind": "match", "stock": "0050", "shares": 1200, "price": 75.3}]),
    ("0050 均價改成 75.3", [{"kind": "match", "stock": "0050", "price": 75.3}]),
    ("0050 領到配息三千塊", [{"kind": "cash_dividend", "stock": "0050", "amount": 3000}]),
    ("0050配股五十股", [{"kind": "stock_dividend", "stock": "0050", "shares": 50}]),
    ("我有台積電一千股均價600", [{"kind": "have", "stock": "台積電", "shares": 1000, "price": 600}]),
    ("0050 一股變四股 分割", [{"kind": "split", "stock": "0050", "ratio": 4}]),
    ("0050分割成四千八百股", [{"kind": "split", "stock": "0050", "shares": 4800}]),
    ("從別家券商轉入0050一千股均價七十", [{"kind": "transfer_in", "stock": "0050", "shares": 1000, "price": 70}]),
    ("0050停損設七十", [{"kind": "stop", "stock": "0050", "price": 70}]),
    ("取消0050停損", [{"kind": "stop", "stock": "0050", "remove": True}]),
    ("把台積電加到自選", [{"kind": "watch", "stock": "台積電"}]),
    ("把台積電從長期自選股拿掉", [{"kind": "watch", "stock": "台積電", "list": "長期", "remove": True}]),
    # 現金、信貸
    ("甲銀行現金改成二十萬；乙銀行領出五千", [cash(amount=200000), cash("乙銀行", delta=-5000)]),
    ("甲銀行剩二十萬零五百", [cash(amount=200500)]),
    ("甲銀行現金 1,234,567", [cash(amount=1234567)]),
    ("中信扣三萬五", [cash("中國信託", delta=-35000)]),
    ("彰銀扣五千", [cash("彰銀", delta=-5000)]),
    ("甲銀行轉五千到乙銀行", [cash(delta=-5000), cash("乙銀行", delta=5000)]),
    ("從甲銀行領五千存到乙銀行", [cash(delta=-5000), cash("乙銀行", delta=5000)]),
    ("甲銀行扣五千進乙銀行三千", [cash(delta=-5000), cash("乙銀行", delta=3000)]),
    ("薪水五萬進甲銀行", [cash(delta=50000)]),
    ("甲銀行美元現金改成一千", [cash(ccy="USD", amount=1000)]),
    ("新增丁丁銀行現金二十萬", [cash("丁丁銀行", new=True, amount=200000)]),
    ("甲銀行扣8900，是剛剛買0050的錢", [cash(paid=True, delta=-8900)]),
    ("拿掉乙銀行的現金", [cash("乙銀行", remove=True)]),
    ("丙銀行信貸還剩四十萬每月還一萬二利率2.5%還到2030年5月", [{"kind": "loan", "bank": "丙銀行", "amount": 400000, "monthly": 12000, "rate": 2.5, "end": "2030-05"}]),
    ("丙銀行信貸利率改成二點五", [{"kind": "loan", "bank": "丙銀行", "rate": 2.5}]),
    # 復原
    ("復原剛剛那筆", {"undo": None}), ("剛剛那筆不要了", {"undo": None}), ("復原第三筆", {"undo": 3}), ("復原第 12 筆。", {"undo": 12}),
]


@pytest.mark.parametrize("text,want", SAID, ids=[t for t, _ in SAID])
def test_heard(text, want):
    assert ok(text) == want


NOT_SURE = [
    # 少一樣：說缺什麼，接著講就好
    ("買了 0050 一百股", "0050 還缺成交價"), ("買了0050 89塊", "0050 買進幾股"), ("買了一百股89塊", "沒聽到是哪一檔"), ("0050一百股八十九塊", "買了還是賣了"),
    ("扣五千", "沒聽到是哪一家銀行"), ("甲銀行扣", "要扣多少"), ("甲銀行二十萬", "改成這麼多，還是增加、減少"), ("丙銀行信貸四十萬", "是還剩多少嗎"),
    ("0050配息每股0.9", "一共領到多少錢"), ("買了0050 100 89塊", "「100」是幾股"), ("買了0050 100股 總共8900", "還缺成交價"),
    # 語音輸入把代號和股數黏在一起
    ("買了0050100股89塊", "分不出代號和股數"), ("買了50100股89塊", "黏在一起"),
    # 名字聽錯：不能只拿前半
    ("南亞課買一張40塊", "沒聽懂「南亞課」"), ("買了台積店", "台積店"),
    # 兩個數字、兩個日期、對不起來
    ("買了0050 100股 200股 89塊", "兩個股數"), ("買了0050 100股 89塊 95塊", "兩個價格"), ("昨天今天買0050一百股89塊", "兩個日期"),
    ("買了0050 100股 89塊 總共9900", "對不起來"),
    # 買賣聽反：同音，用錢的方向抓
    ("賣了0050一百股90塊從甲銀行扣", "方向對不起來"), ("買了0050一百股90塊甲銀行入帳九千", "方向對不起來"),
    # 還沒發生、在問、改口、不確定、反過來
    ("可以買0050嗎", "問問題"), ("0050現在多少", "問問題"), ("幫我買0050一百股89塊", "不會下單"), ("明天買0050一百股89塊", "還沒成交"), ("如果買0050一百股89塊", "還沒成交"),
    ("買了0050 一百股 不對 兩百股 89塊", "改口"), ("沒有買0050一百股89塊", "沒有"), ("買了大概一百股0050 89塊", "確定的數字"), ("買了兩三百股0050 89塊", "確定的數字"),
    ("賣了一半0050 90塊", "不能說一半"), ("甲銀行現金改成負五千", "負的"), ("甲銀行 -5000", "負的"),
    # 不認得的字不會偷偷丟掉
    ("甲銀行 歸零", "聽不懂"), ("買了0050 100股 89塊 好開心", "聽不懂"), ("今天天氣很好", "聽不懂"),
    # 單位不對
    ("買了TQQQ一張80塊", "美股沒有「張」"), ("買0050一百股八十九美元", "台幣"), ("買TQQQ十股八十台幣", "美元"), ("買0050 0.5股 89塊", "不到一股"),
    ("12月30號買0050一百股89塊", "還沒到"), ("2月30號買0050一百股89塊", "沒有「2月30號」"), ("買0050一百股八十九塊手續費20塊", "手續費"),
    ("刪掉0050", ""), ("復原0050", "復原要單獨說"), ("復原第3筆第4筆", "復原要單獨說"), ("", "沒有聽到"), ("，。", "聽不懂"),
    ("買了0050一百股八十九塊，把全部賣掉", ""),
]


@pytest.mark.parametrize("text,why", NOT_SURE, ids=[t or "空白" for t, _ in NOT_SURE])
def test_not_sure_says_why(text, why):
    with pytest.raises(hear.Unclear) as e:
        hear.hear(text, W)
    assert why in str(e.value)


def test_notes_are_shown():
    assert hear.hear("上週五買了0050一百股89塊", W)["notes"] == [(0, "「上週五」當成 12/25，不是的話直接說幾月幾號")]
    assert hear.hear("買了0050一百股89塊甲銀行扣", W)["notes"] == [(1, "照成交價算的，還沒算手續費和稅")]
    assert "沒有動" in hear.hear("用富邦買了0050 100股89塊", W)["notes"][0][1]


@pytest.mark.parametrize("said,want", [("一千兩百", 1200), ("兩萬五", 25000), ("八千九", 8900), ("一百五", 150), ("一百零五", 105), ("一千零五十", 1050), ("8千9", 8900), ("1.5萬", 15000),
                                       ("二十萬五千", 205000), ("一零五", 105), ("十五", 15), ("十五點二", 15.2), ("一億兩千萬", 120000000), ("三十二萬四千五百六十七", 324567), ("20萬", 200000),
                                       ("五零一百", None), ("百", None), ("一千一千", None), ("八十九一百", None)])
def test_numbers(said, want):
    assert hear.cn_value(said) == want


# ---------- 隨機組句子：同一件事換著說，聽到的要一樣 ----------

ONES = "零一二三四五六七八九"


def zh(n: int) -> str:
    """1050 → 一千零五十。"""
    if n >= 10000:
        a, b = divmod(n, 10000)
        return zh(a) + "萬" + (("零" if b < 1000 else "") + zh(b) if b else "")
    out, gap = "", False
    for u, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        d, n = divmod(n, u)
        if d:
            out += ("零" if gap and out else "") + ONES[d] + name
            gap = False
        elif out:
            gap = True
    return out[1:] if out.startswith("一十") else out


def say_price(r, cents: int) -> str:
    a, b = divmod(cents, 100)
    if r.random() < 0.5:
        return f"{r.choice(['', '每股', '成交價', '均價'])}{cents / 100:g}塊"
    if b % 10:
        return f"{zh(a)}點{ONES[b // 10]}{ONES[b % 10]}塊"
    return f"{zh(a)}塊{ONES[b // 10] if b else ''}"


def one(r):
    """隨機一件事：（說法, 該聽到的）。"""
    kind = r.choice(["buy", "buy", "sell", "cash", "cash", "set", "div"])
    n, comma = r.choice([1, 7, 30, 100, 250, 1050, 2000, 13000, 105000]), r.choice(["", "，", " "])
    if kind in ("cash", "set"):
        b, amount = r.choice(["甲銀行", "乙銀行", "國泰世華"]), r.choice([500, 8900, 12345, 200000, 1050000])
        num = r.choice([str(amount), f"{amount:,}", zh(amount)]) + r.choice(["", "元", "塊"])
        if kind == "set":
            return f"{b}{r.choice(['現金改成', '還剩', '餘額是'])}{num}", cash(b, amount=amount)
        w, sign = r.choice([("扣", -1), ("領出", -1), ("存入", 1), ("入帳", 1)])
        return r.choice([f"{b}{w}{num}", f"從{b}{w}了{num}" if w == "扣" else f"{b}{comma}{w}{num}"]), cash(b, delta=sign * amount)
    said, sid = r.choice([("0050", "0050"), ("五零", "五零"), ("台積電", "台積電"), ("2330", "2330"), ("00631L", "00631L"), ("南亞科", "南亞科"), ("一零四", "一零四"), ("00981A", "00981A")])
    if kind == "div":
        return f"{said}{r.choice(['配息', '領到配息', '股息'])}{zh(n + 100)}塊", {"kind": "cash_dividend", "stock": sid, "amount": n + 100}
    day, on = r.choice([("", None), ("今天", "2026-12-28"), ("昨天", "2026-12-27"), ("12月24號", "2026-12-24")])
    cents = r.choice([8900, 8950, 1520, 105000, 725, 4025])
    gap = " " if said[-1].isdigit() else comma
    count = r.choice([f"{gap}{n}股", f"{comma}{zh(n)}股"]) if n % 1000 or n == 1 else r.choice([f"{gap}{n // 1000}張", f"{comma}{zh(n // 1000)}張"])
    verb = r.choice(["買了", "買進", "買"]) if kind == "buy" else r.choice(["賣了", "賣掉", "賣出"])
    text = r.choice([f"{day}{verb}{said}{count}{comma}{say_price(r, cents)}", f"{day}{said}{verb}{count.strip('， ')}{comma}{say_price(r, cents)}"])
    return text, {"kind": kind, "stock": sid, "shares": n, "price": cents / 100, **({"date": on} if on else {})}


def clash(changes) -> bool:
    """買賣和現金剛好差不多、方向又相反的：本來就會擋，隨機測試不比。"""
    t = [(c["shares"] * c["price"] * (-1 if c["kind"] == "buy" else 1)) if "shares" in c else c["amount"] for c in changes if c["kind"] != "cash"]
    return any(c.get("delta") and x and abs(abs(c["delta"] / x) - 1) <= 0.02 and (c["delta"] > 0) != (x > 0) for c in changes for x in t)


@pytest.mark.parametrize("seed", range(20))
def test_said_many_ways(seed):
    """有停頓的都要聽對；一口氣連著講的可以聽不懂，但不能聽錯。"""
    r, tight, missed = random.Random(seed), 0, []
    for _ in range(200):
        parts = [one(r) for _ in range(r.choice([1, 1, 2, 2, 3]))]
        want = [w for _, w in parts]
        if clash(want):
            continue
        gap = r.choice(["", "，", "。", "；", "，然後"])
        text = gap.join(t for t, _ in parts)
        if not gap and any(a[0][-1].isdigit() and b[0][0].isdigit() for a, b in zip(parts, parts[1:])):
            continue  # 8900 後面直接接 0050：誰都分不出來
        run_on = not gap and len(parts) > 1
        tight += run_on
        try:
            got = ok(text)
        except hear.Unclear as e:
            assert run_on, f"{text} → {e}"
            missed.append(f"{text} → {e}")
            continue
        assert got == want, text
    assert len(missed) <= tight * 0.15, missed
