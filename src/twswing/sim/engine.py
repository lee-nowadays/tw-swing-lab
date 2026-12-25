"""逐日模擬：收盤後決定，隔天開盤成交；停損有兩種做法（stop_mode）：
- "intraday"：盤中跌到停損價就賣（券商的觸價停損單）
- "close"：收盤跌破停損價，隔天開盤賣

回測與每天更新的模擬組合用同一套程式：State 可以存成 JSON，隔天接著跑。
成本：手續費 0.1425% 打 6 折（最低 20 元）、證交稅（個股 0.3%、ETF 0.1%）、滑價 0.1%。
零股加收（odd_lot_extra，預設 0）：買賣時只對「實際股數 ÷ 1000 的餘數」那部分的成交金額另外加收，
跟 research/r3.py 的 _odd 同一個算法；法人重驗照 E4 設每邊 0.2%，一般回測不加（結果不變）。
引擎的股數是「金額 ÷ 還原價」，還原價比實際價低時股數被放大、零股算錯（第五輪 F3a）：零股一律用實際股數算，
實際成交價 = 還原成交價 × 成交當天 raw_close ÷ close（當天就知道，不用到未來的除權息），實際股數 = round(股數 ÷ 這個比例)。
持倉股數照舊用還原價的股數（不然取整方式不同，所有數字都會變）。odd_lot_separate_order=True 時，同一筆有整張也有零股
就是兩張委託，手續費分開算、各自最低 20 元（預設關）。

漲跌停（只對個股，price_limits=True）：
- 開盤已經漲停（比前一天收盤或除權息參考價高 9.5% 以上）不買：買不到，網站也不會叫人追
- 一整天鎖跌停（最高 = 最低 = 跌停價附近）賣不掉，留到下一個交易日
- 進場那天開盤就在停損價或更低：不買（網站：「開盤低於停損價就不要買」）
- 個股開盤比訊號日收盤高 4% 以上：不追（MAX_GAP_UP，固定值，不調參）
- skip_capped=True 時，型態算出的停損比 max_stop 還遠（被截到上限）的單不買（預設關，回測另外報告）
沒成交的單記在 skipped（次數）和 skip_log（日期、股票、原因），模擬帳戶會存起來給網站看。
還原價的「開盤 ÷ 前一天收盤」剛好等於實際「開盤 ÷ 參考價」，所以用還原價判斷漲跌停是對的。
2015-06-01 以前台股漲跌幅是 7%，之後是 10%。

第五輪修正（F1、F2、F6）的開關見 Fixes。Engine／Context 沒給 fixes 時用 DEFAULT_FIXES（r5_recheck 判定前 = LEGACY_FIXES，
一般回測、網站模擬組合）；模擬帳戶和每天候選用 FORWARD_FIXES（= R5_FIXES）；重驗和診斷明確用 R5_FIXES。
下市（第五輪 F1）：正式下市（Panel.delisted，來自 stocks.delisted_on，公告就知道）的持股，
在第一個 ≥ 下市日的交易日開盤前，用最後一個有成交的收盤價出場（手續費＋證交稅，不加滑價），記成交、釋出格子。
只處理下市日以前買進的持股（下市日以後還買得到，代表那時還在交易，不是下市）；只在第一個 ≥ 下市日的交易日判斷一次：
那天那檔還有開盤價（還有成交）就不算正式下市（上櫃轉上市、代號重用、重新上市等），不強制出場，記進
delist_still_trading（診斷用）。長期停牌、之後恢復交易的不動（停牌時真的賣不掉）。
delist_value="zero" 是敏感度：下市部位當 0 元（經營問題下市、最後收盤賣不到），只報告。
另外記 halted_days：持有中沒有收盤價（停牌或下市）的天數，給診斷用（twswing.sim.diagnostics），不影響結果。

成交選項 odd_fill（第五輪 F3b，預設 "open" = 照舊）：
- "open"：整筆在開盤成交（現在的做法）
- "after_hours_before_2020"：2020-10-26 盤中零股開始以前，零股只能盤後（13:40～14:30 撮合一次）：
  零股部分（實際股數 ÷ 1000 的餘數）改在成交日（訊號日隔天）收盤成交，整張照舊開盤；買賣都一樣。
  成交日收盤漲停，或收盤 ≤ 這筆的停損價時，零股那部分不買（留現金）。不用訊號日收盤（那等於用到訊號當下的價格）。
  年度再平衡的「部分賣出」（trim）不套用（登記的設定不再平衡，不影響判定）；全部賣出才套用。
  賣出那邊成交日收盤鎖跌停時盤後零股不一定賣得掉：照登記仍算成交，只在 report_counts 記次數。
  已知偏差：盤後零股的買進金額和賣出所得在開盤那一刻就入帳，同一天開盤其他買單看到的現金用到了當天收盤價
  （量很小：只有零股部分，而且通常是每格固定金額）。
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Protocol

import numpy as np

from twswing.analysis.panel import ETF_IDS, Panel


@dataclass(frozen=True)
class Fixes:
    """第五輪引擎修正的開關。Fixes() 是全開（不要改；一般路徑沒給 fixes 時用 DEFAULT_FIXES，見下面）；
    變動歸因表要每個單獨打開跑一次，LEGACY（全關）就是修正前的引擎。
    F3a（零股用實際股數）跟著成本走（Costs.odd_lot_extra > 0 才有差），F3b 是成交選項（Engine 的 odd_fill）。"""
    delist_exit: bool = True  # F1：正式下市的持股在下市日出場
    ma_traded_days: bool = True  # F2：個股均線只算有成交的日子（analysis/patterns.py 的 Features.ma）
    cash_floor: bool = True  # F6：買進時往下扣股數直到現金付得起（舊做法只扣一股，現金偶爾變負幾元）

    def to_dict(self) -> dict:
        return asdict(self)


LEGACY_FIXES = Fixes(delist_exit=False, ma_traded_days=False, cash_floor=False)
# 第五輪重驗登記的修正（F1、F2、F6 全開）。r5_recheck、r5_diagnostics 明確用這個，不靠 Fixes() 的預設值；
# r5_recheck.check_registration 會比對登記 engine.fixes 列的修正跟這裡一致，對不上就拒絕執行。
R5_FIXES = Fixes(delist_exit=True, ma_traded_days=True, cash_floor=True)
# 一般路徑（Context／Engine 沒給 fixes 時：backtest.run／backtest --db、網站「模擬組合」daily.step_portfolios）用的預設。
# r5_recheck 照登記判定、變動歸因表出來以前 = LEGACY_FIXES（不在判定前先露出修正後的個股數字；分析師程式審查第 3 點），
# 判定後用一個 commit 改成 R5_FIXES 並重跑公布。要改就改這裡，不要改 Fixes() 的預設值（重驗、歸因表、測試把它當「全開」）。
DEFAULT_FIXES = LEGACY_FIXES
# 往前跑的（模擬帳戶 E9 前瞻紀錄、每天網站的個股候選）用修正後的引擎，跟 N2 成本同一天切換（web/daily.py 明確傳）。
FORWARD_FIXES = R5_FIXES


def default_fixes() -> Fixes:
    """一般路徑沒給 fixes 時用的（執行時才讀 DEFAULT_FIXES，回歸測試兩種預設都跑）。"""
    return DEFAULT_FIXES


@dataclass(frozen=True)
class Costs:
    commission_rate: float = 0.001425
    commission_discount: float = 0.6
    min_commission: float = 20
    stock_tax: float = 0.003
    etf_tax: float = 0.001
    slippage: float = 0.001
    odd_lot_extra: float = 0.0  # 零股那部分的成交金額每邊另加（E4：0.2%）；0 = 不加
    board_lot: int = 1000  # 一張幾股；股數除以它的餘數是零股
    odd_lot_separate_order: bool = False  # 整張和零股是兩張委託：手續費分開算、各自最低 20 元

    def real_odd(self, shares: int, price: float, factor: float = 1.0) -> tuple[int, float]:
        """(實際零股股數, 實際成交價)。factor = 成交當天實際價 ÷ 還原價（沒有還原過就是 1）。"""
        if factor == 1.0 or not factor > 0:
            return shares % self.board_lot, price
        real = int(round(shares / factor))
        return real % self.board_lot, price * factor

    def odd_lot(self, shares: int, price: float, factor: float = 1.0) -> float:
        """零股加收：只算「實際股數 ÷ 一張的餘數」那部分的成交金額。整張（或沒設 odd_lot_extra）是 0。"""
        if self.odd_lot_extra <= 0 or self.board_lot <= 0:
            return 0  # 整數 0：加上去不會把最低手續費 20 變成 20.0，存出來的 JSON 跟以前一字不差
        odd, real_price = self.real_odd(shares, price, factor)
        return odd * real_price * self.odd_lot_extra

    def commission(self, value: float) -> float:
        return max(self.min_commission, value * self.commission_rate * self.commission_discount)

    def trade_commission(self, shares: int, price: float, factor: float = 1.0) -> float:
        """一筆成交的手續費。odd_lot_separate_order 時，整張和零股各算一次（各自最低 20 元）。"""
        value = shares * price
        if not self.odd_lot_separate_order or self.board_lot <= 0:
            return self.commission(value)
        odd, real_price = self.real_odd(shares, price, factor)
        odd_value = odd * real_price
        if odd == 0 or odd_value >= value - 1e-9:  # 全是整張或全是零股：一張委託
            return self.commission(value)
        return self.commission(value - odd_value) + self.commission(odd_value)

    def tax(self, sid: str, value: float) -> float:
        return value * (self.etf_tax if sid in ETF_IDS or sid.startswith("00") else self.stock_tax)


@dataclass
class Position:
    sid: str
    shares: int
    entry_price: float
    entry_date: str
    stop: float | None = None
    tag: str = ""  # 進場的型態名稱（例如 "pullback"）或規則；舊資料是 "pullback:0"
    days: int = 0
    trail_ma: int | None = None  # 進場時這個型態的出場均線（之後改設定也照這個出場）
    max_stop: float | None = None  # 進場時這個型態的停損上限


@dataclass
class Order:
    sid: str
    side: str  # buy / sell
    value: float | None = None  # 買進金額；None = 用掉所有現金
    stop: float | None = None
    tag: str = ""
    reason: str = ""
    add: bool = False  # True = 已經持有也加碼（年度再平衡用）
    signal_date: str = ""  # 個股型態的訊號日
    stop_capped: bool = False  # 型態算出的停損比上限還遠，停損價是截到上限的
    trail_ma: int | None = None  # 個股型態：出場均線，成交後存進持倉
    max_stop: float | None = None


@dataclass
class Trade:
    date: str
    sid: str
    side: str
    shares: int
    price: float
    reason: str
    pnl: float | None = None
    fee: float = 0.0  # 這筆的手續費加證交稅
    sleeve: str = ""  # 哪一份資金（模擬帳戶用：跟規則、固定 0050、個股）


@dataclass
class State:
    cash: float
    positions: dict[str, Position] = field(default_factory=dict)
    pending: list[Order] = field(default_factory=list)
    last_date: str | None = None
    equity: float = 0.0

    def to_dict(self) -> dict:
        return {
            "cash": self.cash,
            "positions": {k: asdict(v) for k, v in self.positions.items()},
            "pending": [asdict(o) for o in self.pending],
            "last_date": self.last_date,
            "equity": self.equity,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "State":
        return cls(
            cash=d["cash"],
            positions={k: Position(**v) for k, v in d.get("positions", {}).items()},
            pending=[Order(**o) for o in d.get("pending", [])],
            last_date=d.get("last_date"),
            equity=d.get("equity", d["cash"]),
        )


class Book:
    """寬表轉 numpy，逐日查詢用。"""

    def __init__(self, panel: Panel):
        self.panel = panel
        self.dates = [str(d) for d in panel.dates]
        self.index = {d: i for i, d in enumerate(self.dates)}
        cols = list(panel.close.columns)
        self.col = {c: j for j, c in enumerate(cols)}
        self.open = panel.open.reindex(columns=cols).to_numpy()
        self.high = panel.high.reindex(columns=cols).to_numpy()
        self.low = panel.low.reindex(columns=cols).to_numpy()
        self.close = panel.close.to_numpy()
        # 收盤價往前補，用於停牌時估值
        self.close_ffill = panel.close.ffill().to_numpy()
        raw = getattr(panel, "raw_close", None)
        self.raw_close = raw.reindex(index=panel.close.index, columns=cols).to_numpy() if raw is not None else None

    def px(self, arr, i: int, sid: str) -> float:
        j = self.col.get(sid)
        return float("nan") if j is None else float(arr[i, j])

    def real_factor(self, i: int, sid: str) -> float:
        """第 i 天實際價 ÷ 還原價（raw_close ÷ close，當天就知道）。沒有資料或沒還原過是 1。"""
        if self.raw_close is None:
            return 1.0
        raw, adj = self.px(self.raw_close, i, sid), self.px(self.close, i, sid)
        if not (raw > 0 and adj > 0) or raw == adj:
            return 1.0
        return raw / adj


LIMIT_WIDENED_ON = "2015-06-01"  # 這天起漲跌幅 7% → 10%
INTRADAY_ODD_LOT_FROM = "2020-10-26"  # 這天起有盤中零股；以前零股只能盤後
ODD_FILLS = ("open", "after_hours_before_2020")
LIMIT_MARGIN = 0.005  # 跳動單位讓實際漲跌停價略小於 10%，差 0.5% 以內就當作漲跌停


def limit_pct(day: str) -> float:
    return 0.10 if day >= LIMIT_WIDENED_ON else 0.07


MAX_GAP_UP = 0.04  # 個股開盤比訊號日收盤高超過這麼多就不買（固定值）

SKIP_TEXT = {
    "buy_no_open": "沒有開盤價（停牌），沒買",
    "buy_stop_too_far": "型態算出的停損離收盤太遠（超過停損上限），沒買",
    "buy_open_limit_up": "開盤漲停，買不到",
    "buy_gap_up": "開盤比訊號日收盤高 4% 以上，不追",
    "buy_open_below_stop": "開盤就在停損價或更低，沒買",
    "buy_no_cash": "現金不夠買一股",
    "buy_wait_sell": "要換掉的那檔還沒賣掉，先不買",
    "buy_odd_after_hours_skip": "2020-10-26 以前零股只能盤後買：收盤漲停或在停損價以下，零股那部分沒買",
    "sell_no_open": "沒有開盤價（停牌），明天再賣",
    "sell_locked_limit_down": "鎖跌停賣不掉，明天再賣",
    "stop_locked_limit_down": "鎖跌停，停損賣不掉，明天再看",
}


def has_price_limit(sid: str) -> bool:
    """個股有 ±10% 漲跌停；ETF（00 開頭，槓桿型漲跌幅不同）不檢查。"""
    return not sid.startswith("00") and sid not in ETF_IDS


STOP_MODES = ("intraday", "close")


class CatchUpError(RuntimeError):
    """每天往前跑一次補好幾天，期間有已經還原進價格的除權息（要逐日重建，見 Engine.check_catch_up）。"""


class Strategy(Protocol):
    def decide(self, i: int, book: Book, state: State) -> list[Order]: ...


class Engine:
    def __init__(self, book: Book, strategy: Strategy, costs: Costs = Costs(),
                 stop_mode: str = "intraday", price_limits: bool = True,
                 actions: dict[str, list[tuple[str, str, float, float]]] | None = None, label: str = "",
                 skip_capped: bool = False, odd_fill: str = "open", fixes: Fixes | None = None,
                 delist_value: str = "last_close", hold_buy_when_sell_blocked: bool = False):
        """actions：{日期: [(股票, 種類, 除權息前收盤, 參考價)]}，只有「每天往前跑」的模擬要給。

        回測用的是整段還原價，股利已經算在價格裡；每天往前跑時，持有的部位是用當時的價格買的，
        除權息那天要把股利放進現金（分割則調整股數），停損價也跟著還原，才不會少算股利或誤觸停損。

        hold_buy_when_sell_blocked：有賣單停牌或鎖跌停沒賣掉的那天，不做「用掉所有現金」的買單。不然會先用零頭買到
        幾股，之後就算「已經持有」，晚幾天賣掉的錢沒有人去買、一直擺在現金。ETF 規則每天收盤會再排一次，賣掉後照常換。
        模擬帳戶（sim/paper.run_account）、回測的 ETF 規則搜尋和配法比較打開；回測的組合表和網站的模擬組合預設關，
        公布的那幾組沒碰過停牌，開不開都一樣（tests/test_hc_halt_search.py）。
        """
        if stop_mode not in STOP_MODES:
            raise ValueError(stop_mode)
        if odd_fill not in ODD_FILLS:
            raise ValueError(odd_fill)
        if delist_value not in ("last_close", "zero"):
            raise ValueError(delist_value)
        self.odd_fill = odd_fill
        self.fixes = fixes if fixes is not None else default_fixes()
        self.delist_value = delist_value
        self.hold_buy_when_sell_blocked = hold_buy_when_sell_blocked
        self.halted_days: Counter = Counter()  # (股票, 進場日) → 持有中沒有收盤價的天數（診斷用）
        self.delist_still_trading: list[dict] = []  # 有 delisted_on、但下市日當天還有開盤價（不強制出場，診斷用）
        # 只報告的次數（不影響成交）：例如 F3b 盤後零股賣出、成交日收盤在跌停（實際不一定賣得掉）
        self.report_counts: Counter = Counter()
        self.actions = actions or {}
        self.label = label
        self.book = book
        self.strategy = strategy
        self.costs = costs
        self.stop_mode = stop_mode
        self.price_limits = price_limits
        self.skip_capped = skip_capped
        self.skipped: Counter = Counter()  # 沒成交的原因（統計用）
        self.skip_log: list[dict] = []  # 沒成交的明細：日期、股票、原因（模擬帳戶存起來給網站看）

    def _skip(self, i: int, sid: str, key: str, detail: str = "") -> None:
        self.skipped[key] += 1
        text = SKIP_TEXT.get(key, key)
        self.skip_log.append({"date": self.book.dates[i], "stock_id": sid, "reason": text + detail, "kind": key,
                              "sleeve": self.label})

    # ---------- 漲跌停 ----------
    def _prev_close(self, i: int, sid: str) -> float:
        return float("nan") if i <= 0 else self.book.px(self.book.close_ffill, i - 1, sid)

    def opens_limit_up(self, i: int, sid: str) -> bool:
        if not self.price_limits or not has_price_limit(sid):
            return False
        op, prev = self.book.px(self.book.open, i, sid), self._prev_close(i, sid)
        if math.isnan(op) or math.isnan(prev) or prev <= 0:
            return False
        return op >= prev * (1 + limit_pct(self.book.dates[i]) - LIMIT_MARGIN)

    def gap_up(self, i: int, o: Order) -> float | None:
        """個股買單：開盤比訊號日收盤高超過 MAX_GAP_UP 時回傳漲幅（不買），否則 None。ETF 不檢查。"""
        if MAX_GAP_UP is None or not has_price_limit(o.sid) or o.add:
            return None
        # 買單只活一天，訊號日就是前一個交易日；用今天這份還原價裡的前一天收盤，除權息那天也對得上
        op, ref = self.book.px(self.book.open, i, o.sid), self._prev_close(i, o.sid)
        if math.isnan(op) or math.isnan(ref) or ref <= 0:
            return None
        gap = op / ref - 1
        return gap if gap > MAX_GAP_UP + 1e-12 else None

    def locked_limit_down(self, i: int, sid: str) -> bool:
        """一整天都在跌停價（最高 = 最低），賣單排不到。"""
        if not self.price_limits or not has_price_limit(sid):
            return False
        hi, lo, prev = self.book.px(self.book.high, i, sid), self.book.px(self.book.low, i, sid), self._prev_close(i, sid)
        if math.isnan(hi) or math.isnan(lo) or math.isnan(prev) or prev <= 0:
            return False
        return hi <= lo * (1 + 1e-6) and hi <= prev * (1 - limit_pct(self.book.dates[i]) + LIMIT_MARGIN)

    def closes_limit_down(self, i: int, sid: str) -> bool:
        if not self.price_limits or not has_price_limit(sid):
            return False
        c, prev = self.book.px(self.book.close, i, sid), self._prev_close(i, sid)
        if math.isnan(c) or math.isnan(prev) or prev <= 0:
            return False
        return c <= prev * (1 - limit_pct(self.book.dates[i]) + LIMIT_MARGIN)

    def closes_limit_up(self, i: int, sid: str) -> bool:
        if not self.price_limits or not has_price_limit(sid):
            return False
        c, prev = self.book.px(self.book.close, i, sid), self._prev_close(i, sid)
        if math.isnan(c) or math.isnan(prev) or prev <= 0:
            return False
        return c >= prev * (1 + limit_pct(self.book.dates[i]) - LIMIT_MARGIN)

    # ---------- 2020-10-26 以前的盤後零股（F3b 成交選項） ----------
    def _after_hours_odd(self, i: int) -> bool:
        return self.odd_fill == "after_hours_before_2020" and self.book.dates[i] < INTRADAY_ODD_LOT_FROM

    def _odd_split(self, i: int, sid: str, shares: int) -> tuple[int, int] | None:
        """(整張部分股數, 零股部分股數)，都是引擎的股數（還原價）；沒有零股是 None。零股照實際股數判斷。"""
        f = self.book.real_factor(i, sid)
        real = int(round(shares / f)) if f != 1.0 else shares
        odd_real = real % self.costs.board_lot if self.costs.board_lot > 0 else 0
        if real <= 0 or odd_real == 0:
            return None
        odd = shares if odd_real == real else min(shares, int(round(shares * odd_real / real)))
        return (shares - odd, odd) if odd > 0 else None

    # ---------- 成交 ----------
    def _fee(self, i: int, sid: str, shares: int, price: float, sell: bool) -> float:
        """手續費（＋零股加收；賣出再加證交稅）。零股用成交當天的實際股數算（F3a）。"""
        f = self.book.real_factor(i, sid)
        value = shares * price
        fee = self.costs.trade_commission(shares, price, f)
        if sell:
            fee = fee + self.costs.tax(sid, value)
        return fee + self.costs.odd_lot(shares, price, f)

    def _sell(self, i: int, state: State, pos: Position, price: float, reason: str, trades: list[Trade],
              odd_after_hours: bool = True) -> None:
        if odd_after_hours and self._after_hours_odd(i):
            split = self._odd_split(i, pos.sid, pos.shares)
            close = self.book.px(self.book.close, i, pos.sid)
            if split and close > 0:  # 零股部分在今天收盤（盤後零股）賣
                board, odd = split
                if self.closes_limit_down(i, pos.sid):
                    # 收盤鎖跌停時盤後零股不一定賣得掉：照登記仍算成交，只報告次數（分析師程式審查建議 4）
                    self.report_counts["sell_odd_after_hours_close_limit_down"] += 1
                price = (board * price + odd * close * (1 - self.costs.slippage)) / pos.shares
        value = pos.shares * price
        fee = self._fee(i, pos.sid, pos.shares, price, sell=True)
        state.cash += value - fee
        cost_basis = pos.shares * pos.entry_price
        trades.append(Trade(self.book.dates[i], pos.sid, "sell", pos.shares, price, reason, value - fee - cost_basis,
                            fee, self.label))
        del state.positions[pos.sid]

    def _execute_open(self, i: int, state: State, trades: list[Trade]) -> None:
        slip = self.costs.slippage
        keep: list[Order] = []
        for o in [o for o in state.pending if o.side == "sell"]:
            pos = state.positions.get(o.sid)
            if pos is None:
                continue
            op = self.book.px(self.book.open, i, o.sid)
            if math.isnan(op):
                keep.append(o)  # 停牌，下一個交易日再賣
                self._skip(i, o.sid, "sell_no_open")
                continue
            if self.locked_limit_down(i, o.sid):
                keep.append(o)  # 鎖跌停賣不掉，下一個交易日再賣
                self._skip(i, o.sid, "sell_locked_limit_down")
                continue
            self._sell(i, state, pos, op * (1 - slip), o.reason, trades)
        for o in [o for o in state.pending if o.side == "buy"]:
            if o.sid in state.positions and not o.add:
                continue
            if self.hold_buy_when_sell_blocked and keep and o.value is None and not o.add:
                self._skip(i, o.sid, "buy_wait_sell")
                continue
            op = self.book.px(self.book.open, i, o.sid)
            if math.isnan(op) or op <= 0:
                if not o.add:
                    self._skip(i, o.sid, "buy_no_open")
                continue
            if self.skip_capped and o.stop_capped:
                self._skip(i, o.sid, "buy_stop_too_far")
                continue
            if self.opens_limit_up(i, o.sid):
                self._skip(i, o.sid, "buy_open_limit_up")
                continue
            gap = self.gap_up(i, o)
            if gap is not None:
                self._skip(i, o.sid, "buy_gap_up", f"（高 {gap:.1%}）")
                continue
            if o.stop is not None and not math.isnan(o.stop) and op <= o.stop:
                # 停損價是用訊號日的價格算的；開盤就在停損價或更低，不買
                self._skip(i, o.sid, "buy_open_below_stop")
                continue
            price = op * (1 + slip)
            budget = state.cash if o.value is None else min(o.value, state.cash)
            # 預留手續費（和零股加收：先當全部都是零股估，偏保守）
            odd = self.costs.odd_lot_extra
            shares = int(budget / (price * (1 + self.costs.commission_rate * self.costs.commission_discount + odd)))
            if o.value is None:
                shares = int((budget - self.costs.min_commission) / (price * (1.001 + odd)))
            if shares <= 0:
                if not o.add:
                    self._skip(i, o.sid, "buy_no_cash")
                continue
            value = shares * price
            fee = self._fee(i, o.sid, shares, price, sell=False)
            if value + fee > state.cash:
                shares -= 1
                value = shares * price
                fee = self._fee(i, o.sid, shares, price, sell=False)
                # 往下扣到現金付得起為止（F6）。關掉 cash_floor、又沒有零股加收或零股另一張委託時照舊只扣一股
                # （最低手續費 20 元比預留的高時現金會變負幾元，修正前的行為）
                while ((self.fixes.cash_floor or odd > 0 or self.costs.odd_lot_separate_order)
                       and shares > 0 and value + fee > state.cash):
                    shares -= 1
                    value = shares * price
                    fee = self._fee(i, o.sid, shares, price, sell=False)
                if shares <= 0:
                    if not o.add:
                        self._skip(i, o.sid, "buy_no_cash")
                    continue
            if self._after_hours_odd(i):
                shares, price, value, fee = self._buy_odd_after_hours(i, o, state, shares, price)
                if shares <= 0:
                    continue
            state.cash -= value + fee
            old = state.positions.get(o.sid)
            if old is not None:  # 加碼：平均成本
                total = old.shares + shares
                old.entry_price = (old.shares * old.entry_price + value + fee) / total
                old.shares = total
            else:
                stop = o.stop if o.stop is not None and not math.isnan(o.stop) else None
                state.positions[o.sid] = Position(o.sid, shares, (value + fee) / shares, self.book.dates[i], stop, o.tag,
                                                  trail_ma=o.trail_ma, max_stop=o.max_stop)
            trades.append(Trade(self.book.dates[i], o.sid, "buy", shares, price, o.reason, None, fee, self.label))
        state.pending = keep

    def _buy_odd_after_hours(self, i: int, o: Order, state: State, shares: int,
                             price: float) -> tuple[int, float, float, float]:
        """2020-10-26 以前：整張開盤買、零股成交日收盤買（盤後零股）。回傳 (股數, 平均成交價, 金額, 費用)。"""
        fee = self._fee(i, o.sid, shares, price, sell=False)
        split = self._odd_split(i, o.sid, shares)
        if split is None:
            return shares, price, shares * price, fee
        board, odd = split
        close = self.book.px(self.book.close, i, o.sid)
        stop = o.stop if o.stop is not None and not math.isnan(o.stop) else None
        missed = not close > 0 or self.closes_limit_up(i, o.sid) or (stop is not None and close <= stop)
        if missed:
            self._skip(i, o.sid, "buy_odd_after_hours_skip")
            odd, odd_px = 0, 0.0
        else:
            odd_px = close * (1 + self.costs.slippage)
        while True:
            n = board + odd
            if n <= 0:
                if not o.add and not (missed and board == 0 and split[0] == 0):
                    self._skip(i, o.sid, "buy_no_cash")
                return 0, price, 0.0, 0.0
            value = board * price + odd * odd_px
            avg = value / n
            fee = self._fee(i, o.sid, n, avg, sell=False)
            if value + fee <= state.cash:
                return n, avg, value, fee
            if odd > 0:  # 收盤比開盤高、錢不夠：先少買零股
                odd -= 1
            else:
                board -= 1

    def _check_stops(self, i: int, state: State, trades: list[Trade]) -> None:
        if self.stop_mode == "close":
            selling = {o.sid for o in state.pending if o.side == "sell"}
            for pos in state.positions.values():
                if pos.stop is None or pos.sid in selling:
                    continue
                close = self.book.px(self.book.close, i, pos.sid)
                if not math.isnan(close) and close < pos.stop:
                    state.pending.append(Order(pos.sid, "sell", reason="收盤跌破停損價"))
            return
        for pos in list(state.positions.values()):
            if pos.stop is None:
                continue
            low = self.book.px(self.book.low, i, pos.sid)
            if math.isnan(low) or low > pos.stop:
                continue
            if self.locked_limit_down(i, pos.sid):
                self._skip(i, pos.sid, "stop_locked_limit_down")
                continue  # 鎖跌停，停損單排不到；隔天再看
            op = self.book.px(self.book.open, i, pos.sid)
            price = min(op, pos.stop) if not math.isnan(op) else pos.stop
            self._sell(i, state, pos, price * (1 - self.costs.slippage), "停損", trades)

    # ---------- 再平衡用：開盤賣掉一部分／加碼 ----------
    def open_value(self, i: int, state: State) -> float:
        total = state.cash
        for pos in state.positions.values():
            px = self.book.px(self.book.open, i, pos.sid)
            if math.isnan(px):
                px = self._prev_close(i, pos.sid)
            total += pos.shares * (px if not math.isnan(px) else pos.entry_price)
        return total

    def trim(self, i: int, state: State, fraction: float, reason: str, trades: list[Trade]) -> None:
        """每個部位在今天開盤賣掉 fraction（無條件進位到整股）。停牌或鎖跌停的不賣。"""
        fraction = min(max(fraction, 0.0), 1.0)
        for pos in list(state.positions.values()):
            op = self.book.px(self.book.open, i, pos.sid)
            if math.isnan(op) or self.locked_limit_down(i, pos.sid):
                continue
            n = min(pos.shares, math.ceil(pos.shares * fraction - 1e-9))
            if n <= 0:
                continue
            if n == pos.shares:
                self._sell(i, state, pos, op * (1 - self.costs.slippage), reason, trades)
                continue
            price = op * (1 - self.costs.slippage)
            value = n * price
            fee = self._fee(i, pos.sid, n, price, sell=True)
            state.cash += value - fee
            trades.append(Trade(self.book.dates[i], pos.sid, "sell", n, price, reason, value - fee - n * pos.entry_price,
                                fee, self.label))
            pos.shares -= n

    # ---------- 除權息、分割（每天往前跑的模擬才有） ----------
    SPLIT_RATIO = 0.6  # 參考價比前一天收盤低四成以上，當成分割或減資：調股數，不是發股利

    def apply_actions(self, i: int, state: State, trades: list[Trade]) -> None:
        """除權息日開盤前：持倉的股利入帳或調股數、停損跟著還原；還沒成交的買單停損也跟著還原。

        - 掛單（昨天收盤排的買單）的停損是訊號日的價格，今天這份 Book 的前一天收盤已經還原過，
          停損也要乘同一個比例，不然開盤可能被誤判成「低於停損不買」，或買到後停損偏高（F4a）。
        - 減資（kind=capital_reduction，或參考價高於前一天收盤、比例 > 1）一律調股數、總價值不變；
          不能當股利，否則「股利」是負的、現金變負（F4c）。現金減資退回的錢沒有另外入帳（缺減資比例資料），
          用股數近似，總價值是對的。
        """
        for sid, kind, before, after in self.actions.get(self.book.dates[i], []):
            if not before or not after or before <= 0 or after <= 0:
                continue
            ratio = after / before
            if abs(ratio - 1) < 1e-9:
                continue
            for o in state.pending:
                if o.sid == sid and o.side == "buy" and o.stop is not None and not math.isnan(o.stop):
                    o.stop *= ratio
            pos = state.positions.get(sid)
            if pos is None:
                continue
            if kind in ("split", "capital_reduction") or ratio < self.SPLIT_RATIO or ratio > 1:
                shares = int(round(pos.shares / ratio))
                if shares == 0:
                    # 剩不到 1 股：照前一天收盤折成現金、結束這個部位（不收費用，總價值不變）
                    value = pos.shares * before
                    state.cash += value
                    trades.append(Trade(self.book.dates[i], sid, "sell", pos.shares, before,
                                        f"分割或減資後剩不到 1 股：{pos.shares:,} 股折成現金",
                                        value - pos.shares * pos.entry_price, 0.0, self.label))
                    del state.positions[sid]
                    state.pending = [o for o in state.pending if not (o.sid == sid and o.side == "sell")]
                    continue
                trades.append(Trade(self.book.dates[i], sid, "split", shares - pos.shares, after,
                                    f"分割或減資：{pos.shares:,} 股變成 {shares:,} 股", None, 0.0, self.label))
                pos.entry_price *= pos.shares / shares
                pos.shares = shares
            else:
                # 除權息：每股 (前一天收盤 − 參考價) 當成現金股利（除權的配股也用等值現金近似）
                amount = pos.shares * (before - after)
                state.cash += amount
                trades.append(Trade(self.book.dates[i], sid, "dividend", pos.shares, before - after,
                                    f"除權息，每股 {before - after:.2f} 元入帳", amount, 0.0, self.label))
            if pos.stop is not None:
                pos.stop *= ratio

    # ---------- 下市（F1） ----------
    def exit_delisted(self, i: int, state: State, trades: list[Trade]) -> None:
        delisted = getattr(self.book.panel, "delisted", None)
        if not delisted or not state.positions:
            return
        day = self.book.dates[i]
        prev_day = self.book.dates[i - 1] if i > 0 else None
        for pos in list(state.positions.values()):
            d = delisted.get(pos.sid)
            if not d or day < d or pos.entry_date >= d:
                continue  # 沒有下市日、還沒到、或下市日以後才買的（那時還在交易，不是下市）
            if prev_day is not None and prev_day >= d:
                continue  # 只在第一個 ≥ 下市日的交易日判斷一次
            op = self.book.px(self.book.open, i, pos.sid)
            if not math.isnan(op) and op > 0:
                # 下市日當天還有成交：不算正式下市，不強制出場（只用當天開盤有沒有價格，不看未來）
                self.delist_still_trading.append({"stock_id": pos.sid, "delisted_on": d, "date": day,
                                                  "entry_date": pos.entry_date, "sleeve": self.label})
                continue
            state.pending = [o for o in state.pending if o.sid != pos.sid]
            reason = f"下市（{d}）"
            if self.delist_value == "zero":
                trades.append(Trade(day, pos.sid, "sell", pos.shares, 0.0, reason + "：敏感度，當 0 元",
                                    -pos.shares * pos.entry_price, 0.0, self.label))
                del state.positions[pos.sid]
            else:
                last = self._prev_close(i, pos.sid)
                last = last if not math.isnan(last) and last > 0 else pos.entry_price
                self._sell(i, state, pos, last, reason + "：照最後收盤價出場", trades, odd_after_hours=False)

    def open_phase(self, i: int, state: State, trades: list[Trade]) -> None:
        if self.actions:
            self.apply_actions(i, state, trades)
        if self.fixes.delist_exit:
            self.exit_delisted(i, state, trades)
        self._execute_open(i, state, trades)

    def close_phase(self, i: int, state: State, trades: list[Trade]) -> float:
        self._check_stops(i, state, trades)
        for pos in state.positions.values():
            pos.days += 1
            if math.isnan(self.book.px(self.book.close, i, pos.sid)):
                self.halted_days[(pos.sid, pos.entry_date)] += 1
        state.equity = self.equity(i, state)
        state.pending = state.pending + self.strategy.decide(i, self.book, state)
        state.last_date = self.book.dates[i]
        return state.equity

    def equity(self, i: int, state: State) -> float:
        total = state.cash
        for pos in state.positions.values():
            px = self.book.px(self.book.close_ffill, i, pos.sid)
            total += pos.shares * (px if not math.isnan(px) else pos.entry_price)
        return total

    def step(self, i: int, state: State, trades: list[Trade]) -> float:
        self.open_phase(i, state, trades)
        return self.close_phase(i, state, trades)

    def check_catch_up(self, lo: int, hi: int) -> None:
        """每天往前跑（有給 actions）一次跑好幾天時，期間（第一天以後）有「這份 Book 已經還原進去」的除權息就報錯（F4b）。

        Book 是用「到最後一天為止」的除權息還原的：除權息日以前的價格都被往下乘了，但持倉的成本、停損是當時的價格，
        補跑期間新買的部位停損又是還原後的價格，除權息那天 apply_actions 再乘一次就重複調整。
        正確做法是一天一天跑、每天用「到那天為止」的資料重建 Book（sim.paper.run_account_daily）。
        第一天的除權息沒關係：那天開盤前 apply_actions 會把持倉和掛單調成跟 Book 一樣。"""
        if not self.actions or hi - lo <= 1:
            return
        applied = getattr(self.book.panel, "actions_applied", None) or frozenset()
        for d in self.book.dates[lo + 1:hi]:
            hit = [sid for sid, *_ in self.actions.get(d, []) if (sid, d) in applied]
            if hit:
                raise CatchUpError(f"一次往前跑 {hi - lo} 天（{self.book.dates[lo]}～{self.book.dates[hi - 1]}），"
                                   f"中間 {d} 有除權息（{'、'.join(sorted(set(hit)))}）已經還原進價格："
                                   "要一天一天用到那天為止的資料重建再跑")

    def window(self, state: State, start: str | None, end: str | None) -> tuple[int, int]:
        dates = self.book.dates
        lo = 0 if start is None else int(np.searchsorted(dates, start))
        hi = len(dates) if end is None else int(np.searchsorted(dates, end, side="right"))
        if state.last_date is not None:
            lo = max(lo, int(np.searchsorted(dates, state.last_date, side="right")))
        return lo, hi

    def run(self, state: State, start: str | None = None, end: str | None = None) -> tuple[list[tuple[str, float]], list[Trade]]:
        """從 start 跑到 end（含），回傳 (每日淨值, 成交紀錄)。state 會被更新。"""
        dates = self.book.dates
        lo, hi = self.window(state, start, end)
        self.check_catch_up(lo, hi)
        curve, trades = [], []
        for i in range(lo, hi):
            curve.append((dates[i], self.step(i, state, trades)))
        return curve, trades
