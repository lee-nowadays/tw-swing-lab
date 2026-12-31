# 台灣人做「美股隔日沖」的實際成本與可行性

查詢日 2026-12-31（台灣）。做法定義：美股收盤買、下一個交易日開盤賣，每天做；一趟＝一買一賣。

**讀這份之前先知道三件事**

- 證據分級：【官】券商／交易所／政府官方頁；【媒】新聞整理；【推】我從規則推出來的，沒有官方頁直接寫；【未查證】。
- 官方頁是用網頁擷取工具讀的，工具回傳的是它整理過的文字，有時是幾天前的存檔。「存檔日」就是那份存檔的日期。元大的 PDF 我沒能另外下載原檔核對。
- 沒登入、沒開戶、沒填任何表單。

---

## 0. 結論

1. **決定生死的是手續費率，不是規費。** 0.08% 的複委託，一趟來回 16.2 bps；每天做一年 252 趟，光手續費就約本金的 41%（單利相加）。零佣金券商一趟只有約 0.2 bps，一年約 0.5%。
2. **「最低 35 美元」對多數大券商的網路單已不成立**，但 2026-12-31 今天有一批優惠到期。已確認延到 2027 年底的只有國泰。
3. **用台幣交割會每趟都換匯**，不是只付一次。以台銀牌告估，一趟再多約 30 bps。做隔日沖一定要選美元交割。
4. **IBKR 的現金帳戶不能每天做**：當天早上賣的錢，當天收盤不能用。要融資（margin）帳戶，或把資金分兩半輪流。Firstrade、嘉信可以用未交割款再買。
5. **MOC／MOO（收盤／開盤市價單）：** Firstrade、IBKR 有官方說明；嘉信的 thinkorswim 有收盤單。複委託只找到永豐金有「限定開盤／限定收盤」，而且市價只能賣。

---

## 1. 複委託手續費

### 1a. 官方頁讀到的

| 券商 | 牌告（網路） | 現行網路優惠 | 每筆最低 | 優惠到期 | 來源 |
|---|---|---|---|---|---|
| 國泰 | 讀不到（牌告頁被網站擋下） | **個股 0.08%；ETF 每筆 3 美元（買、賣各收）** | 個股網路單無低消；人工單 10 美元 | **個股：2027/12/31**；ETF 沒看到到期日 | 【官】[活動頁](https://istockapp.cathaysec.com.tw/Marketing/usstock)，存檔 2026-12-30 |
| 永豐金 | 0.08%～1%，最低 0.01～100 美元 | 0.08%，**只限當月累計成交 5 萬美元以內**，超過用原費率 | 優惠頁寫「無最低」；費率頁寫最低 0.01 美元 | **2026/12/31（今天）** | 【官】[費率頁](https://www.sinotrade.com.tw/Ovs/Ovs_6_2)，存檔 2026-12-23；[交易規則頁](https://www.sinotrade.com.tw/richclub/invest/guide/us-stock-trading)，標示 2026 年 10 月 |
| 富邦 | **0.25%** | 0.06%，限 2026 新戶、用 AI PRO、當月 5 萬美元以內 | 網路單「免收最低手續費」；人工單 1%、最低 50 美元 | 0.06%：**2026/12/31（今天）** | 【官】[海外股票頁](https://www.fbs.com.tw/OverseasStocks/OverseasStocks)，存檔 2026-12-30 |
| 凱基 | 沒寫；人工單 1%、最低 39.9 美元 | 0.1% | 免收 | **2027/1/3** | 【官】[收費標準](https://www.kgi.com.tw/zh-tw/product-overview/stock-trading/foreign-stock/rate)，存檔 2026-12-30 |
| 元大 | 0.1%～1%；人工 1%、最低 50 美元 | 0.1%（媒體 2026-11 整理） | 電子「無低消」 | 沒查到 | 【官】[費用一覽表](https://www.yuanta.com.tw/eyuanta/webfile/resourcesFile/3c103956-6ef4-49e2-b2b6-6ef507420344.pdf)（無日期）；【媒】[工商時報](https://www.ctee.com.tw/news/20261125701041-430201) |
| 台新 | **0.5%**；人工 0.7% | 優惠頁打不開 | **35 美元**（電子、人工都是） | — | 【官】[交易資訊頁](https://www.tssco.com.tw/trading-info/)，2026-12-31 查 |
| 中信 | 官網打不開，**費率未查到** | 媒體稱夜盤比照盤中費率、免最低 | 媒體稱取消美股電子單低收 | 沒查到 | 【媒】[數位時代](https://www.bnext.com.tw/article/93374/us-stock-overnight-trading-taiwan)（截至 2026-12-07）、[工商時報](https://www.ctee.com.tw/news/20261228700170-439901)（2026-12-28） |
| 玉山 | — | 0.08%（媒體） | 免低消（媒體） | 沒查到 | 【媒】[經濟日報](https://money.udn.com/money/story/5613/9817162)，2026-10-15 |
| 兆豐 | — | 每股 0.1 美元「每股 GO」（媒體） | 免低消（媒體） | 2026/12/31 | 【媒】工商時報，同上 |

工商時報那張表註明依各券商 2026/11/17 官方公告整理。

### 1b. 幾個容易踩到的地方

- **「當月 5 萬美元」對每天做的人幾乎沒用。** 買和賣都算成交額的話，一個月 21 天，每趟只能做 50,000 ÷ 2 ÷ 21 ≈ **1,190 美元**。【推】每趟 10,000 美元，第 3 天就超過，之後用原費率。
- **元大費用表的美國欄有一項「系統服務費 USD 3（單筆）」**，[作業手冊](https://www.yuanta.com.tw/eyuanta/webfile/resourcesFile/b1348f0b-7243-4ae8-9f9d-fd8e87167a0c.pdf)（編輯日 2026-01-07）也有。文件沒說是不是每筆買賣都收。**用元大前要先問清楚**，若每筆都收，一趟多 6 美元。
- 國泰 ETF 每筆 3 美元：每邊金額大於 3,750 美元時，比 0.08% 便宜（3 ÷ 0.0008）。

---

## 2. 海外券商

| 項目 | Firstrade | 嘉信 Schwab International | IBKR Pro Fixed | IBKR Pro Tiered |
|---|---|---|---|---|
| 台灣能開 | 能，[官方名單](https://help.firstrade.info/en/articles/9268315-can-i-open-an-international-account)有 Taiwan（2026-05-07） | 開戶頁有[台灣居民專用說明](https://international.schwab.com/open-account-step-2TAI) | 能，[國家名單](https://www.interactivebrokers.com/en/accounts/open-account-country-list.php)有 Taiwan（存檔 2026-10-27） | 同左 |
| 股票／ETF 佣金 | [$0](https://www.firstrade.com/trading/pricing) | [$0](https://international.schwab.com/pricing)（上市股票與 ETF 線上單） | [每股 $0.005](https://www.interactivebrokers.com/en/pricing/commissions-stocks.php) | 每股 $0.0035（月 30 萬股內） |
| 每筆最低 | 無 | 無 | **$1.00** | **$0.35** |
| 每筆上限 | — | — | 成交額 1% | 成交額 1% |
| 最低入金 | [無](https://www.firstrade.com/content/zh-tw/international) | [無](https://international.schwab.com/us-investing-brokerage-account)（個人／聯名） | 未查 | 未查 |
| MOC／MOO 另收 | 費用頁沒列 | 費用頁沒列 | 費用頁沒列加收 | 轉嫁交易所費，見下 |

- **IBKR Lite 台灣不能用。** 官方寫明只給美國居民。[官方頁](https://www.interactivebrokers.com/en/trading/why-ibkr-lite.php)（存檔 2026-10-26）
- **moomoo／富途：** moomoo 官方可開戶名單為美、加、星、澳、日、馬、紐，**沒有台灣**。[官方頁](https://www.moomoo.com/us/hant/learn/moomoo-available-countries)（截至 2026 年）。富途香港／牛牛是否收台灣人，沒查到官方頁。
- 金管會 2026-09 有一則提醒民眾勿透過未核准機構投資的新聞稿，搜尋看得到標題，頁面打不開，內容未讀。

**開收盤競價的每股費用（只有 Tiered 會轉嫁）**

| 交易所 | 開盤單 | 收盤單 | 來源 |
|---|---|---|---|
| Nasdaq（QQQ 等） | $0.0015 | $0.0016（量最小的級距） | 【官】[Nasdaq 價目表](https://www.nasdaqtrader.com/trader.aspx?id=pricelisttrading2)存檔 2026-12-30；[IBKR 頁](https://www.interactivebrokers.com/en/accounts/fees/INETstkfee.php)數字相同 |
| NYSE Arca（SPY 等） | $0.0015（散戶單 $0.0005） | $0.0012（散戶單 $0.0008） | 【官】[Arca 費用表](https://www.nyse.com/publicdocs/nyse/markets/nyse-arca/NYSE_Arca_Marketplace_Fees.pdf)，生效 2026-12-11 |
| NYSE | $0.0010 | MOC $0.0010、LOC $0.0011 | 【官】[IBKR 頁](https://www.interactivebrokers.com/en/accounts/fees/NYSEstkfee.php)，存檔 2026-10-26 |

Tiered 另加清算費每股 $0.0002。以 200 美元的股票算，競價費一趟約 0.16 bps，影響很小。

---

## 3. 美國規費（只有賣出收）

| 項目 | 現行 | 2027 | 來源 |
|---|---|---|---|
| SEC Section 31 | **每百萬美元 $20.60**（0.00206%＝0.206 bps），2026-04-04 起 | **沒有 FY2027 公告**。官方列表最新一則 Section 31 就是這則；2026-08-21 那則是註冊費（6(b)），無關 | 【官】[SEC 公告](https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2)2026-02-27；[公告列表](https://sec.gov/rules-regulations/fee-rate-advisories)存檔 2026-12-28 |
| FINRA TAF | **2026-10-01～12-31 暫停收（$0）** | **2027-01-01 恢復：每股 $0.000195，單筆上限 $9.79**，到 2028 年底不變 | 【官】[SR-FINRA-2026-021](https://www.finra.org/sites/default/files/2026-09/SR-FINRA-2026-021.pdf)、[SR-FINRA-2026-020](https://www.finra.org/sites/default/files/2026-09/SR-FINRA-2026-020.pdf) |
| CAT fee（買賣都算） | CAT Fee 2026-1：每股 $0.000001；IBKR 向客戶收每股 $0.000003（存檔 2026-10-27） | CAT Fee 2027-1：每股 $0.000008 | 【官】[SR-FINRA-2026-031](https://www.finra.org/sites/default/files/2026-12/SR-FINRA-2026-031.pdf)；IBKR 費用頁 |

- **CAT 會不會轉嫁：** FINRA 文件引述 SEC 的說法，認知券商可以轉嫁。IBKR 有列。Firstrade、嘉信、複委託的費用頁沒看到。金額小到可以忽略。
- **來源不一致：** [FINRA 規則頁](https://www.finra.org/rules-guidance/rulebooks/corporate-organization/section-1-member-regulatory-fees)擷取到的是每股 $0.000166、上限 $8.30。我採用上面兩份 2026 年申報文件，因為[嘉信](https://international.schwab.com/pricing)（2026-01-12 起）和台新的費用頁也是 $0.000195。
- 複委託也轉收這 0.00206%（永豐、富邦、凱基、元大、台新都寫）。元大一份舊公告寫明無條件進位到美分，小額單會略高。

---

## 4. 換匯與匯款

**「只在進出金時付一次」只對美元交割成立。**

| 交割方式 | 每趟換匯？ | 依據 |
|---|---|---|
| 複委託・台幣交割 | **會。** 買進前台幣換美元，賣出後換回台幣 | 【官】[國泰交割幣別說明](https://istockapp.cathaysec.com.tw/SubOAM/Intro)；[元大手冊](https://www.yuanta.com.tw/eyuanta/webfile/resourcesFile/b1348f0b-7243-4ae8-9f9d-fd8e87167a0c.pdf)也寫台幣交割由券商代為結匯 |
| 複委託・美元交割 | 不會，換匯時機自己決定 | 同上 |
| 海外券商 | 不會，錢一直是美元 | 【推】 |

**點差多少：** 台灣銀行 2026-12-31 美元即期買入 33.02、賣出 33.12（[官方牌告](https://rate.bot.com.tw/xrt/quote/2026-12/USD)）。一進一出 0.10 ÷ 33.07 ≈ **30 bps**，單邊約 15 bps。各券商、銀行給複委託客戶的實際優惠匯率**沒查到官方數字**。

| 匯款費用 | 金額 | 來源 |
|---|---|---|
| 永豐銀行臨櫃匯出 | 手續費 200＋郵電費 400 元；全額到匯再加 750 元 | 【官】[收費標準](https://bank.sinopac.com/MMA8/Docdownload/永豐銀行各項收費標準及公告事項.pdf)，115/10/1 生效 |
| 台北富邦匯出 | 每筆 600 元；全額到匯再加 800 元 | 【官】[收費表](https://www.fubon.com/banking/document/form/TW/deposit_fee.pdf)，115.08 |
| Firstrade | 匯入 0；匯出 25 美元（中轉行可能另收） | 【官】[說明](https://help.firstrade.info/en/articles/9260062-what-are-the-fees-for-wire-transfers)2024-07-15；[特別服務費](https://www.firstrade.com/trading/pricing/special-services) |
| 嘉信 | 匯出 25 美元，電子管道 0 | 【官】[收費手冊](https://disclosures.schwab.com/SchwabDashboard/61256/REG23060SI.pdf)2026-07。這份是「經投顧服務」的版本，個人國際戶是否相同未確認 |
| IBKR | 頁面打不開，未查到 | — |

---

## 5. 買賣價差與競價

| 標的 | 數字 | 來源 |
|---|---|---|
| SPY | 30 天中位價差 **0.00%**（四捨五入後），中間價 $736.24，2026-12-29 | 【官】[State Street](https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy) |
| SPY 換算 | 若價差是最小跳動 1 美分 ≈ **0.14 bps** | 【推】 |
| QQQ | Invesco 四個官方頁都沒擷取到數字。1 美分 ÷ $680.84 ≈ 0.15 bps | 【推】價格來自 [ETF Central](https://www.etfcentral.com/fund/QQQ)，2026-12-24 |
| Nasdaq-100 一籃子 | 新整股單位上路後 **4.5 bps**（之前 5.5） | 【官】[Nasdaq 研究](https://www.nasdaq.com/articles/new-round-lots-helped-decrease-spreads)，2025-12-04 |
| 高價股（META、TSLA、ADBE 這組） | 平均 25 bps | 同上。是整組平均，不代表 META、TSLA 本身 |

- 最小報價單位改成半美分的規定**還沒上路**，SEC 延到 2027 年 11 月第一個營業日。[SEC 命令](https://www.sec.gov/files/rules/exorders/2026/34-105656.pdf)，2026-06-11
- **競價是單一價格：** Nasdaq 說明開收盤撮合產生「單一的開盤價或收盤價」（[FAQ](https://www.nasdaq.com/docs/2020/04/03/openclose_faqs.pdf)）；[NYSE](https://www.nyse.com/markets/nyse-arca/trading-info) 也寫每次競價以單一價成交。所以不付價差。
- **價格衝擊：** NYSE 研究，大到日均量 2.5% 的收盤單，立即影響約為平均價差的 0.3 倍（Russell 1000 股票）。[NYSE](https://www.nyse.com/data-insights/closing-auction-immediate-market-impact-price-drift-and-transaction-cost-of-trading)。散戶的量在 SPY、QQQ 可視為 0。【推】
- 但別人的單會推價：Nasdaq 研究，不平衡訊息公布後，收盤價平均移動 5.5 bps，略大於一個平均價差。[Nasdaq](https://www.nasdaq.com/articles/how-much-does-the-moc-imbalance-matter-2019-09-27)，2019 年資料

---

## 6. 做不做得到

### 6a. 截止時間（冬令＝台灣快 13 小時，夏令＝12 小時）

| 事項 | 美東 | 台灣冬令 | 台灣夏令 |
|---|---|---|---|
| 開盤／收盤 | 9:30／16:00 | 22:30／次日 05:00 | 21:30／次日 04:00 |
| Nasdaq 開盤市價單（MOO） | 9:28 前 | 22:28 | 21:28 |
| Nasdaq MOC | 15:55 前 | 04:55 | 03:55 |
| Nasdaq LOC | 15:58 前（15:55 後可能被改價） | 04:58 | 03:58 |
| NYSE MOC／LOC | 15:50 | 04:50 | 03:50 |
| NYSE MOO／LOO | 可下到該股開盤為止 | — | — |
| NYSE Arca MOO／LOO（SPY） | 9:29 起不能取消；9:29:55 起不收 | 22:29 | 21:29 |
| NYSE Arca MOC／LOC（SPY） | 15:59 起只收反向單 | 04:59 | 03:59 |
| **Firstrade 開盤單** | **9:15 前**，9:28 後不能改 | **22:15** | 21:15 |
| **Firstrade 收盤單** | **15:40 前**，15:45 後不能改 | **04:40** | 03:40 |
| 嘉信 thinkorswim MOC | 15:45 前 | 04:45 | 03:45 |
| IBKR | NYSE 單 15:45 送出後不能改；Nasdaq 單 15:50 | 04:45／04:50 | 03:45／03:50 |
| 永豐金 限定開盤／限定收盤 | 9:25／15:45 前送達交易所 | 22:25／04:45 | 21:25／03:45 |

來源：【官】[Nasdaq FAQ](https://www.nasdaq.com/docs/2020/04/03/openclose_faqs.pdf)、[NYSE 競價頁](https://www.nyse.com/trade/auctions)（存檔 2026-12-30）、[Firstrade](https://help.firstrade.info/en/articles/9264553-what-are-the-aon-opg-and-clo-order-instructions)（2024-09-18）、[thinkorswim](https://toslc.thinkorswim.com/center/howToTos/thinkManual/Trade/Order-Entry-Tools)、[IBKR](https://www.interactivebrokers.com/support/faq/content/could-not-cancel-modify-market-49256514)、[永豐金](https://www.sinotrade.com.tw/ec/eleader1/NW20241001.pdf)（2024/10）。台灣時間是我換算的。2027 年夏令從 3 月 14 日開始（[TVBS](https://news.tvbs.com.tw/money/4059107)）。美股提早收盤日要另看。

實務上，收盤單可以**睡前先掛**；如果進場條件要看當天尾盤，就得凌晨 4 點多下單。【推】

### 6b. 各券商支不支援

| 券商 | MOC／LOC | MOO／LOO | 依據 |
|---|---|---|---|
| Firstrade | 有（CLO） | 有（OPG） | 【官】同上 |
| IBKR | 有，所有平台 | 有，部分平台；零股數量（非 100 股整數）可下 | 【官】[單別表](https://www.interactivebrokers.com/en/trading/ordertypes.php?m=marketCloseModal)、[FAQ](https://www.interactivebrokers.com/support/faq/content/market-open-order-less-than-56704679) |
| 嘉信 | thinkorswim 有 | 沒查到。官方只說休市時掛的市價單會在下次開盤成交（[說明](https://international.schwab.com/content/stock-order-types-and-conditions-overview)） | 【官】國際戶能否用 thinkorswim 的 MOC 未確認 |
| **永豐金** | 智慧單「限定收盤」；**市價只能賣** | 「限定開盤」；市價只能賣 | 【官】2024/10 文件。買進能不能掛限定收盤、能不能搭限價，**文件沒寫**。另一官方頁又寫「目前僅開放限價委託」，要問營業員 |
| 元大 | 手冊沒有；委託一律限價 | 沒有這種單，但**預約單可參與開盤撮合** | 【官】作業手冊 2026-01-07 |
| 台新 | 沒寫 | 盤前委託會送到主要交易所參與開盤撮合 | 【官】交易資訊頁 |
| 富邦、國泰、凱基 | **官方頁沒寫** | 沒寫 | 讀得到的頁面都沒提 |
| 中信 | 官網打不開 | — | — |

### 6c. 沒有 MOC／MOO 怎麼辦【推】

- **賣在開盤：** 開盤前掛一張價格壓低的限價賣單（盤中時段、當日有效）。它會進開盤競價，以單一開盤價成交，不是以你掛的低價成交。Nasdaq FAQ 說明盤前收到的一般限價單會參加開盤撮合。
- **買在收盤：** 收盤前 1～2 分鐘掛略高於賣價的限價單。這是盤中成交，**不是官方收盤價**：付半個價差，再加最後幾分鐘的價格偏差（方向不定，回測應加雜訊）。

### 6d. 近 24 小時交易

- **已經開始。** Nasdaq 與 NYSE Arca 於 2026-12-06 美東 21:00（台灣 12-07 10:00）起，每週 5 天、每天 23 小時，20:00–21:00 休息。[Nasdaq](https://www.nasdaq.com/23-5-trading)、[NYSE](https://www.nyse.com/trade/trading-information)、[中央社](https://www.cna.com.tw/news/afe/202612230072.aspx)
- **開收盤競價不變。** Nasdaq 官方：9:30–16:00 時段不變，16:00 收盤競價仍是正式收盤，夜盤沒有競價。[FAQ](https://nasdaq.com/docs/nasdaq-global-trading-hours-faqs-for-issuers)
- 台灣已開夜盤：兆豐、群益、中信、康和（12-07），國泰（12-14），元大（12-23 報導）。夜盤只收限價單。
- **下單要選「盤中／正規盤」。** 選到「全時段」，賣單可能在盤前就成交，不是開盤價。【推】

---

## 7. 交割與違規

**T+1。** 你的循環：週一早上賣 A → 週一收盤用這筆錢買 B → 週二開盤賣 B。

| 帳戶 | 能不能每天做 | 依據 |
|---|---|---|
| Firstrade 現金戶 | **可以，依定義不算違規**（GFV＝賣款還沒交割就賣掉新買的） | 【官】[GFV 說明](https://help.firstrade.info/en/articles/9264416-what-is-a-good-faith-violation-gfv)2024-09-17。隔夜庫存賣出款當天可再買，是從「可用未交割資金買進」推得 |
| 嘉信現金戶 | **可以。** 週一賣款週二交割，週二賣 B 不算違規 | 【官】[嘉信國際](https://international.schwab.com/story/understanding-stock-settlement-dates-violations)2025-08-29。「週一買、週二賣不違規」是照它的定義推的，它舉的違規例子都是當天就賣 |
| **IBKR 現金戶** | **不行。** 只能用已交割現金買，當天賣款要等下一個營業日 | 【官】[IBKR](https://www.interactivebrokers.com/support/faq/content/buying-power-less-than-available-699740704) |
| IBKR 融資戶 | 可以用未交割款 | 【官】[IBKR](https://www.interactivebrokers.com/support/faq/articles/margin-general-71874465)。台灣客戶的最低淨值沒查清楚 |
| 複委託・永豐金 | 可以，當日賣出金額計入美股購買力 | 【官】[常見問題](https://www.sinotrade.com.tw/inside/pages/foreign-stocks-intro/faq.html)，存檔 2026-12-30 |
| 複委託・元大 | 可以，T 日賣出款在 T～T+1 日可當購買力 | 【官】作業手冊 Q6 |
| 複委託・其他家 | 沒查到 | — |

- **原則來源：** SEC 投資人教育頁：可以用賣款買新股，只要在原賣款交割前不賣掉新股。[Investor.gov](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/updated-9)
- **灰色地帶：** 交割日當天「開盤」時，前一天賣款算不算已交割，官方頁沒有逐分鐘寫。嘉信有一處寫「週三早上交割」。正式做之前問券商一次。
- **真正會違規的情況：** 當天開盤賣、當天買、當天又賣。
- **Free riding**（沒付錢先買再賣）：一次就可能凍結 90 天。這個做法只要用自己的錢就不會發生。
- **算不算 day trade：不算。** 定義是同一天買賣同一檔（[Investor.gov](https://www.investor.gov/additional-resources/news-alerts/alerts-bulletins/margin-rules-day-trading)）。注意：同一檔 ETF「早上賣、收盤買」是同一天先賣後買，字面上碰到「selling and purchasing」。早上賣的是前一天的庫存，通常不計，但**這點沒找到官方頁直接說明**。
- **PDT 規則已改：** FINRA 取消「pattern day trader」與 2.5 萬美元門檻，2026-06-04 生效，券商可過渡到 2027-10-20。[Regulatory Notice 26-10](https://www.finra.org/rules-guidance/notices/26-10)。過渡期內個別券商可能還用舊規則。

---

## 8. 稅

| 項目 | 規則 | 來源 |
|---|---|---|
| 美國・價差 | 一年待在美國不到 183 天的非居民，一般不課 | 【官】[IRS](https://www.irs.gov/individuals/international-taxpayers/fixed-determinable-annual-or-periodical-fdap-income) |
| 美國・股利 | 扣 30%（按總額） | 同上；富邦費用頁也寫股息扣 30% |
| 台灣・海外所得 | 全年滿 **100 萬台幣**就要全數計入基本所得額；基本所得額超過 **750 萬**的部分課 20% | 【官】[財政部稅務入口網](https://www.etax.nat.gov.tw/etwmain/tax-info/understanding/tax-saving-manual/national/individual-income-tax/6xKrvGR)，更新 115-04-15 |
| 台灣・虧損 | 只能抵**同一年**的海外財產交易所得，不能留到以後 | 同上 |

- **除息日：** 除息日前買進就有股利，除息日當天賣掉，股利仍歸賣方。[Investor.gov](https://www.investor.gov/introduction-investing/investing-basics/glossary/ex-dividend-dates-when-are-you-entitled-stock-and)。所以只抱隔夜的人**每次股利都領到，也每次被扣 30%**。
- 除息日開盤價會先扣掉股利。回測不能只用未還原價格，也不能直接用全額還原價格。正確算法：隔夜報酬 ＝（開盤價 ＋ 0.7 × 股利）÷ 前日收盤價 − 1。【推】
- **拖累多大：** SPY 分配率 1.08%（2026-12-29，State Street）× 30% ≈ **每年 0.32%**，和長抱一樣。

---

## 9. 財報時間

- S&P 1500 成分股 2016-12～2026-09 共 48,545 份財報申報，**92% 在開盤前或 16:05 之後**。[arXiv 2611.39750](https://arxiv.org/pdf/2611.39750)（論文，未確認是否經同儕審查）
- S&P 500，2022 Q3～2023 Q3：開盤前 56%、收盤後 44%。[Nasdaq](https://nasdaq.com/articles/earnings-announcements-sliced-and-diced)

個股隔日沖幾乎每次財報都會抱到。停損單在休市缺口下擋不住。

---

## 10. 建議回測用的成本情境

### 公式

N＝每邊金額（美元），P＝股價，r＝手續費率，m＝每筆最低，S＝N ÷ P 股數

```
賣出規費 Reg = N × 0.0000206 + min(9.79, S × 0.000195)
比例制       = 2 × max(m, r × N) + Reg
每筆固定制   = 2 × f + Reg
IBKR Fixed   = 2 × min(max(1, 0.005 S), 0.01 N) + 2S × 0.000008 + Reg
IBKR Tiered  = 2 × min(max(0.35, 0.0035 S), 0.01 N)
               + S × (0.0016 + 0.0015) + 2S × (0.0002 + 0.000008) + Reg
來回成本 bps = 總額 ÷ N × 10,000
```

用 2027 年費率（TAF 恢復）。未計進位到美分、滑價、換匯、匯款、股利稅。假設可以買到剛好的金額；實際上 736 美元的 SPY，1,000 美元只買得起 1 股。

### 每種帳戶的參數

| 情境 | (a) 比例成本（來回 bps） | (b) 固定／最低（來回美元） |
|---|---|---|
| A 零佣金（Firstrade、嘉信） | 0.21 | 0 |
| B IBKR Tiered | 0.21 ＋ 每股約 $0.0107（P=200 時共 0.74 bps） | 最低 0.70 |
| C IBKR Fixed | 0.21 ＋ 每股約 $0.0102（P=200 時共 0.72 bps） | 最低 2.00 |
| D 國泰 ETF | 0.21 | 6.00 |
| E 複委託 0.08%（國泰個股） | 16.21 | 0 |
| F 複委託 0.1%（凱基、元大優惠） | 20.21 | 0 |
| G 複委託 0.25%（富邦牌告） | 50.21 | 0 |
| H 台新牌告 0.5%、最低 35 | 100.21 | 最低 70 |
| ＋台幣交割 | 每趟再加約 30（台銀牌告估） | — |

### 來回成本 bps（P = 200 美元）

| 情境 | 1,000 | 3,000 | 10,000 | 30,000 | 100,000 |
|---|---|---|---|---|---|
| A 零佣金 | 0.2 | 0.2 | 0.2 | 0.2 | 0.2 |
| B IBKR Tiered | 7.4 | 2.7 | 1.1 | 0.7 | 0.7 |
| C IBKR Fixed | 20.2 | 6.9 | 2.2 | 0.9 | 0.7 |
| D 國泰 ETF $3 | 60.2 | 20.2 | 6.2 | 2.2 | 0.8 |
| E 複委託 0.08% | 16.2 | 16.2 | 16.2 | 16.2 | 16.2 |
| F 複委託 0.1% | 20.2 | 20.2 | 20.2 | 20.2 | 20.2 |
| G 複委託 0.25% | 50.2 | 50.2 | 50.2 | 50.2 | 50.2 |
| H 台新 0.5%／35 | 700.2 | 233.6 | 100.2 | 100.2 | 100.2 |
| 元大 0.1%，若系統費 $3 每筆都收 | 80.2 | 40.2 | 26.2 | 22.2 | 20.8 |

股價只影響 B、C。P = 736（SPY）時：B 為 7.3／2.6／1.0／0.5／0.4，C 為 20.2／6.9／2.2／0.9／0.4。

### 算式範例

- **E，10,000 美元：** 2 × 10,000 × 0.0008 = 16.00；規費 10,000 × 0.0000206 = 0.206，加 50 股 × 0.000195 = 0.010；合計 16.216 美元 → **16.2 bps**
- **D，10,000 美元：** 2 × 3 = 6.00，加規費 0.216 = 6.216 美元 → **6.2 bps**
- **C，1,000 美元：** 5 股 × 0.005 = 0.025，不到 1 美元，收 1；2 × 1 = 2.00，加規費約 0.022 → **20.2 bps**

### 一年 252 趟要先賺多少才打平（單利相加，每趟本金固定）

| 每趟成本 | 一年 |
|---|---|
| 0.21 bps（A） | 0.5% |
| 6.2 bps（D，1 萬美元） | 15.6% |
| 16.2 bps（E） | 40.8% |
| 20.2 bps（F） | 50.9% |
| 50.2 bps（G） | 126.5% |

### 滑價建議（另外加）【推】

- 用 MOC＋MOO 做 SPY／QQQ：基準 0，壓力測試來回 1 bp。
- 大型個股用競價：基準 1～2 bps，壓力 5 bps。
- 複委託用尾盤限價買、盤前限價賣：SPY／QQQ 加 0.5～2 bps，個股加 3～6 bps；另對買價加隨機偏差。
- 這些是我抓的假設值，不是查到的數字。

**建議主情境：** A（海外零佣金）、D（國泰 ETF，用自己的實際金額）、E（複委託 0.08%）。訊號若在 E 之下還有利潤才算穩；只在 A 之下有利潤，就代表必須用海外券商。

---

## 11. 沒查到的

| 項目 | 找過哪裡 |
|---|---|
| 國泰牌告費率、委託單別、賣款能否當天再買 | 官網費用頁、美股 FAQ、交易資訊頁都被網站擋下；活動頁沒寫 |
| 中信全部官方數字 | 收費標準 PDF、交易手冊 2026-06、活動頁、客服頁都打不開 |
| 永豐金、富邦、兆豐 2027 年優惠 | 官方頁仍寫到 2026/12/31；搜尋沒有續辦公告 |
| 台新網路優惠 | 活動頁打不開；另一頁只有牌告 |
| 富邦、國泰、凱基的 MOC／MOO | 官方頁沒提，搜尋無結果 |
| 永豐金限定收盤能否買進 | 官方文件沒寫 |
| 元大系統服務費 3 美元的收取條件 | 兩份官方文件都只寫「單筆」 |
| 各家複委託的實際換匯點差 | 國泰頁沒給數字；永豐頁正文讀不到；改用台銀牌告代替 |
| QQQ 官方價差 | Invesco 四個頁面 |
| 個別大型股（AAPL、NVDA 等）的價差 bps | Nasdaq、NYSE、Cboe、SIFMA 文章都沒有單檔數字 |
| SEC FY2027 Section 31 費率 | SEC 公告列表，沒有 |
| IBKR 匯出匯款費、台灣客戶融資戶最低淨值 | 說明頁打不開或沒寫明適用對象 |

計算程式：`/home/user/us-overnight-work/costs_calc.py`
