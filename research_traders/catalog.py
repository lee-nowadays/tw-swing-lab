"""交易員／投資人公開分享的策略清單（2026-12-23 建立）。
每一筆：id、類別、名稱、來源、原作規則（照公開版本）、這裡怎麼測（含和原作不同的地方）、市場、
資料、狀態、前一條線（research/new-ideas-1222）是否測過、結論。
狀態：tested＝這個分支測過（有程式和數字）；earlier＝前一條線測過、規則和原作一致、這裡沒重做；
retest＝前一條線測過但這裡用新引擎重跑（當交叉驗證或原作規則不同）；todo＝還沒測；
no_data＝缺資料測不了（寫原因）；partial＝只能用代理資料測一部分。
執行 python -I research_traders/catalog.py 會重寫 CATALOG.md（含統計）。
"""
import json
from pathlib import Path

E = []


def add(id_, cat, name, source, rules, impl, market, data, status, earlier=None, verdict=None, url=None, claim=None):
    E.append(dict(id=id_, cat=cat, name=name, source=source, url=url, rules=rules, impl=impl, market=market,
                  data=data, status=status, earlier=earlier, claim=claim, verdict=verdict))


TF, MOM, ALLOC, MR, VOL, SEAS, LEV, STK, TWC = ("趨勢", "動能輪動", "固定配置", "均值回歸", "波動度", "季節日曆",
                                               "槓桿ETF", "個股選股", "台股籌碼基本面")

# ---------------- 趨勢 ----------------
add("T01", TF, "200 日均線", "Zweig《Winning on Wall Street》等常見；網站美股現行規則",
    "收盤在 200 日均線上持有，跌破換現金", "SPY、QQQ；台股用加權指數訊號，(a) 0050/現金 (b) 正二/0050",
    "美台", "本機", "tested", earlier="網站規則", verdict="QQQ 8.7%/-27%，SPY 6.7%/-25%；換手 6～7 次/年，被來回洗")
add("T01b", TF, "200 日均線 ±2% 帶寬", "網站台股現行規則；TradingView 常見 buffer 版本",
    "站上 200 日線 2% 才進，跌破 2% 才出", "同 T01", "美台", "本機", "tested", earlier="網站規則",
    verdict="SPY 8.4%/-22%、QQQ 9.6%/-27%，比不加帶寬好；台股正二/0050＝網站現行 35.7%/-45.1%")
add("T02", TF, "Faber 10 個月均線", "Meb Faber (2007) A Quantitative Approach to Tactical Asset Allocation, SSRN 962461",
    "每月底收盤 > 過去 10 個月底收盤平均 → 下個月持有，否則國庫券", "月底收盤決定、下一個交易日開盤換",
    "美台", "本機", "tested", claim="長期報酬接近抱股，波動和最大跌幅大幅降低",
    verdict="作者說法在美股長期成立：^GSPC 1995 起 8.9%/-25%（抱 9.0%/-57%）、^NDX 14.1%/-36%（抱 14.1%/-83%）；但 SPY 2022 後只 3～4%；台股 0050 版 17.4% 輸抱著 21.6%（batch1b 有 8/12 個月鄰近參數）")
add("T03", TF, "黃金交叉 50/200", "常見教科書規則（Investopedia 等）", "50 日線在 200 日線上持有，否則現金",
    "同 T01", "美台", "本機", "retest", earlier="bt_traders.py、bt_cross.py",
    verdict="QQQ 11.5%/-29%（這批 QQQ 最高）；SPY 8.4%/-34%；台股輸。和前一條線數字一致（10.9～11.3%）")
add("T04", TF, "Weinstein 30 週均線（第二階段）", "Stan Weinstein (1988)《Secrets for Profiting in Bull and Bear Markets》",
    "週收盤站上「上升中」的 30 週均線買進（Stage 2），週收盤跌破 30 週均線賣出",
    "週五收盤決定（30 週＝週收盤 30 期平均，上升＝比上週高），下週一開盤", "美台", "本機", "tested",
    verdict="SPY 8.2%/-19%、QQQ 10.2%/-30%；但 20 週明顯變差、^GSPC 1995 起只 7.0%（輸抱著和 Faber），不穩；台股正二版 31.4%/-41.7%（報酬少 4 點）")
add("T05", TF, "12 個月時間序列動能", "Moskowitz, Ooi & Pedersen (2012) Time Series Momentum, JFE；Antonacci 絕對動能",
    "每月底：過去 12 個月報酬 > 國庫券 → 持有，否則現金", "月底決定；台股比 0", "美台", "本機", "tested",
    verdict="QQQ 10.9%/-30%、SPY 8.5%/-34%；台股輸")
add("T06", TF, "MACD 12/26/9 交叉", "Gerald Appel (1970s)；技術分析入門書常見", "MACD 上穿訊號線買、下穿賣",
    "日線", "美台", "本機", "tested", verdict="一年換 20 次，SPY 3.1%、QQQ 2.6%，成本加倍後幾乎歸零。不採用")
add("T07", TF, "Supertrend 10/3", "Olivier Seban；TradingView 最熱門指標之一", "收盤在 Supertrend 線上持有、跌破出場",
    "ATR 10 期（Wilder 平滑）×3", "美台", "本機", "tested", verdict="SPY 5.6%、QQQ 6.7%/-45%，輸抱著和 200 日線")
add("T08", TF, "一目均衡表 雲突破", "一目山人（細田悟一）；常見規則", "收盤突破雲上緣買、跌破雲下緣賣",
    "轉換 9、基準 26、先行 52，雲往前移 26 天", "美台", "本機", "tested", verdict="SPY 6.4%、QQQ 7.0%；輸 200 日線")
add("T09", TF, "拋物線 SAR", "J. Welles Wilder (1978)《New Concepts in Technical Trading Systems》",
    "SAR 在價格下方持有、反轉出場", "0.02/0.2，只做多", "美台", "本機", "tested",
    verdict="一年換 25 次，SPY 0.2%、QQQ 1.1%。不採用")
add("T10", TF, "ADX/DMI 趨勢", "Wilder (1978)", "+DI > −DI 且 ADX > 25 進場，+DI < −DI 出場", "14 期",
    "美台", "本機", "tested", verdict="只在場 22～31% 的時間，SPY 2.2%、QQQ 4.3%。不採用")
add("T11", TF, "海龜／唐奇安通道 20/10、55/20", "Richard Dennis 海龜規則（Curtis Faith《Way of the Turtle》公開）",
    "突破 N 日高買、跌破 M 日低賣（只做多，不含加碼和 2N 停損）", "收盤突破（用前 N 日高低）", "美台", "本機",
    "retest", earlier="bt_traders.py",
    verdict="SPY 3.0～5.1%、QQQ 4.9～5.2%；台股正二版 28.7%/-40.8%。輸 200 日線，和前一條線一致")
add("T12", TF, "Chandelier 出場", "Chuck LeBeau；Alexander Elder 推廣", "創 22 日收盤新高進場，收盤跌破 22 日最高價 − 3×ATR 出場",
    "原作只有出場規則，進場用 22 日新高（我加的）", "美台", "本機", "tested", verdict="SPY 5.3%、QQQ 6.0%；輸")
add("T13", LEV, "槓桿輪動 LRS", "Gayed & Bilello (2016) Leverage for the Long Run, SSRN 2741701",
    "指數在 200 日線上持 2 倍或 3 倍槓桿 ETF，下方持國庫券", "SPY→SSO/UPRO、QQQ→QLD/TQQQ（上市前合成）；台股加權→00631L/現金",
    "美台", "本機", "tested", claim="報酬和風險都優於抱指數或抱槓桿",
    verdict="QQQ→QLD 13.1%/-47%、→TQQQ 15.9%/-62%（抱 QQQ 10.6%/-70%），說法大致成立但跌幅仍深；台股 31.0%/-47.8% 輸現行")
add("T14", LEV, "TQQQ 200 日線 +5% 進 / −3% 出", "TradingView 公開腳本「TQQQ 200 SMA 5% Entry 3% Exit」；r/LETFs 常見",
    "QQQ 高於 200 日線 5% 買 TQQQ，低於 3% 賣回現金；另有 SPY +4%/−3% 版", "訊號看 QQQ 或 SPY 收盤，隔天開盤",
    "美台", "本機", "tested", url="https://www.tradingview.com/script/VfrwgjA6-TQQQ-200-SMA-5-Entry-3-Exit-since-2010-Metrics-by-DE",
    claim="2010 起報酬遠高於抱 QQQ",
    verdict="2001 起 22.2%/-62%、2010 起 28.2%（真 TQQQ），2022 後 13.7%/-47%；SPY 版 2022 後只 4%。網格：進場帶寬 +2～5%、出場 0～−1% 一整片都比 200 日線好（TQQQ 18～23%），出場帶寬拉到 −5% 時 2022 後變差。跌幅都在 −58% 以上")
add("T15", TF, "均線多頭排列", "PTT 股票板、Mobile01 常見說法（非單一作者）",
    "收盤 > 月線(20) > 季線(60) > 年線(240) 才做多，跌破季線出場", "同 T01", "美台", "本機", "tested",
    verdict="只在場一半時間，SPY 3.2%、QQQ 5.8%、台股 0050 版 9.5%。不採用")
add("T16", TF, "年線（240 日）多空", "台灣常見「年線之上偏多」", "加權站上年線做多、跌破出場", "同 T01", "美台", "本機",
    "tested", verdict="和 200 日線差不多但略差（台股正二版 30.0%/-50%）")
add("T17", TF, "季線（60 日）多空", "台灣常見「站上季線做多」", "站上 60 日線做多、跌破出場", "同 T01", "美台", "本機",
    "tested", verdict="換手 15 次/年，全部輸 200 日線")

# ---------------- 動能輪動（多資產） ----------------
add("M01", MOM, "Antonacci 全球股票動能 GEM", "Gary Antonacci (2014)《Dual Momentum Investing》",
    "每月底：美股 12 個月報酬 > 國庫券 → 持美股或非美股（12 個月報酬較高者）；否則持綜合債 AGG",
    "SPY、EFA、AGG（AGG 上市前用 IEF）", "美", "Actions 抓 yfinance", "tested", claim="長期報酬高於股票、跌幅約一半", verdict="2004 起 8.2%/-34%，同期 SPY 10.4%/-55%；2022 後 6.1%。書出版（2014）後沒有贏股票，只是跌幅較小")
add("M02", MOM, "加速雙動能 ADM", "EngineeredPortfolio.com (2018)，TuringTrader 有實作",
    "每月底：分數＝1＋3＋6 個月報酬相加；SPY 與國際小型股 SCZ 取分數高者，兩者都負→長債 TLT",
    "SPY、SCZ、TLT", "美", "Actions 抓 yfinance", "tested", url="https://turingtrader-com.web.app/portfolios/ep-accelerating-dual-momentum", verdict="2009 起 10.3%/-37%，同期 SPY 14.3%/-34%，報酬少 4 點、跌幅沒少；2022 後 1.9%。不成立")
add("M03", MOM, "Keller 警覺資產配置 VAA-G4", "Keller & Keuning (2017) Breadth Momentum and Vigilant Asset Allocation, SSRN 3002624",
    "每月底：13612W 動能（12×1月＋4×3月＋2×6月＋12月報酬）；攻擊 SPY/EFA/EEM/AGG 全部 >0 持最強攻擊，否則持防守 LQD/IEF/SHY 最強",
    "照原作", "美", "Actions 抓 yfinance", "tested", verdict="2005 起 8.8%/-22%（SPY 10.4%/-55%），2022 後只 0.8%，一年換手 15 次。2017 發表後表現差")
add("M04", MOM, "Faber GTAA5（各自 10 個月均線）", "Faber (2007) 同 T02",
    "SPY、EFA、IEF、VNQ、DBC 各 20%，各自月底在 10 個月均線上才持有，否則那份放國庫券", "照原作", "美",
    "Actions 抓 yfinance", "tested", verdict="2007 起 4.6%/-15%，固定各 20% 是 5.6%/-47%：擇時把跌幅砍掉七成，但報酬只有 SPY（10.2%）的一半")
add("M05", MOM, "Faber 常春藤動能前 3", "Faber & Richardson (2009)《The Ivy Portfolio》",
    "5 資產（同 M04）取 3/6/12 個月平均報酬前 3 名，且在 10 個月均線上才持有", "照原作", "美", "Actions 抓 yfinance", "tested", verdict="2007 起 7.1%/-24%，比 GTAA5 好，仍輸 SPY 3 點")
add("M06", MOM, "Faber 類股輪動", "Faber (2010) Relative Strength Strategies for Investing, SSRN 1585517；StockCharts ChartSchool 版",
    "9 個 SPDR 類股取 3 個月漲幅前 3 等權、月換；S&P 500 月底跌破 10 個月均線全部出場",
    "XLB XLE XLF XLI XLK XLP XLU XLV XLY", "美", "本機", "tested", earlier="N8（沒有大盤濾網，和原作不同）",
    url="https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/trading-strategies/fabers-sector-rotation-trading-strategy", verdict="8.6%/-23%（SPY 8.7%/-55%），跌幅小很多；但 2022 後 6.1% vs SPY 10.1%；拿掉大盤濾網 7.9%/-49%，還輸 9 類股等權（9.0%）。類股動能本身沒加分，好處來自 10 個月均線")

# ---------------- 固定配置 ----------------
add("A01", ALLOC, "永久組合", "Harry Browne (1999)《Fail-Safe Investing》",
    "股票、長債、黃金、現金各 25%，每年再平衡", "SPY、TLT、GLD、BIL（BIL 上市前用國庫券）", "美", "本機", "tested", verdict="2005 起 7.0%/-17%、Sharpe 0.95（SPY 10.4%/-55%、0.6）：報酬少、跌幅小，符合原作定位")
add("A02", ALLOC, "全天候（簡化版）", "Tony Robbins (2014)《Money: Master the Game》引述 Ray Dalio",
    "股 30%、長債 40%、中債 15%、黃金 7.5%、商品 7.5%，每年再平衡", "SPY、TLT、IEF、GLD、DBC", "美",
    "Actions 抓 yfinance", "tested", verdict="2007 起 6.4%/-23%，2022 後 1.7%（股債同跌）")
add("A03", ALLOC, "黃金蝴蝶", "Portfolio Charts（Tyler）", "全市場、小型價值、長債、短債、黃金各 20%，每年再平衡",
    "VTI、IJS、TLT、SHY、GLD", "美", "Actions 抓 yfinance", "tested", verdict="2005 起 7.5%/-19%，2022 後 5.3%")
add("A04", ALLOC, "股債 60/40", "經典基準", "60% 股、40% 中期公債，每季再平衡", "SPY、IEF", "美", "本機", "tested", verdict="2003 起 8.4%/-32%（SPY 11.1%/-55%）")
add("A05", LEV, "HFEA", "Bogleheads 論壇 Hedgefundie (2019)", "55% UPRO、45% TMF，每季再平衡",
    "上市前用合成", "美", "Actions 抓 yfinance（TMF）", "retest", earlier="bt_traders.py（全部合成）", verdict="2003 起 17.1%/-71%（2010 起真 ETF 21.0%），2022 後 -10.2%/-70%。和前一條線一致")
add("A06", LEV, "9-sig", "Jason Kelly (2015)《The 3% Signal》", "TQQQ/債 60/40 起，每季 TQQQ 目標成長 9%，多賣少買；指數跌 30% 不賣",
    "前一條線已照書實作", "美台", "本機", "earlier", earlier="bt_traders.py",
    verdict="合成 TQQQ 28.2%，最大跌幅 -94%（2008）；台股 00631L 版 35.2%/-50.4%")
add("A07", LEV, "正二＋現金再平衡", "PTT 常見", "00631L 50～60%＋現金，每月／每季再平衡", "前一條線已測", "台", "本機",
    "earlier", earlier="bt_traders.py", verdict="19～24%/-31～-37%，和 0050 差不多")
add("A08", ALLOC, "定期定額擇時（跌破均線多買）", "常見理財文章", "每月定額，跌破 200 日線或跌 20% 多買", "前一條線已測",
    "美台", "本機", "earlier", earlier="bt_batch8.py", verdict="全部輸每月照買")

# ---------------- 均值回歸 ----------------
add("R01", MR, "Connors RSI(2)", "Connors & Alvarez (2008)《Short Term Trading Strategies That Work》",
    "收盤在 200 日線上、RSI(2) < 5 收盤買；收盤站上 5 日線賣", "收盤成交（原作）＋隔天開盤", "美台", "本機", "retest",
    earlier="bt_traders.py", claim="勝率高（七、八成）",
    verdict="只在場 5～7% 時間，年化 3～4%；台股 0050 版 3.9%。和前一條線一致")
add("R02", MR, "Connors Double 7s", "Connors & Alvarez (2009)", "200 日線上、收盤創 7 日新低買，創 7 日新高賣", "收盤成交",
    "美台", "本機", "retest", earlier="bt_traders.py", verdict="SPY 5.1%、QQQ 4.8%、台股 2.4%")
add("R03", MR, "Connors 累積 RSI", "Connors & Alvarez (2008)", "200 日線上、兩天 RSI(2) 相加 < 35 買，RSI(2) > 65 賣",
    "收盤成交", "美台", "本機", "tested", verdict="SPY 3.8%、QQQ 4.5%，在場 11～13%。輸")
add("R04", MR, "Connors VIX 拉伸", "Connors & Alvarez (2008) 同上；TradingMarkets 文章",
    "SPY 在 200 日線上、VIX 連 3 天收在 10 日均線 5% 以上 → 收盤買，RSI(2) > 65 賣", "收盤成交；只美股", "美",
    "本機", "tested", verdict="SPY 2.3%、QQQ 2.7%，在場 8%。輸")
add("R05", MR, "IBS 收盤位置", "Quantified Strategies 等部落格", "收盤在當日區間下 20% 買，上 20% 賣", "收盤成交",
    "美台", "本機", "retest", earlier="bt_traders.py",
    verdict="QQQ 收盤成交 10.3%（≈抱著，在場 38%），隔天開盤只 6.8%；一年換 58 次；台股虧損")
add("R06", MR, "布林通道下軌", "John Bollinger《Bollinger on Bollinger Bands》常見用法",
    "收盤跌破下軌（20 日、2 標準差）買，回到中線賣", "隔天開盤", "美台", "本機", "tested", verdict="SPY 3.6%、QQQ 4.1%、台股 -2%")
add("R07", MR, "RSI(14) 30 買 70 賣", "Wilder (1978)；最常見入門規則", "RSI14 < 30 買、> 70 賣", "隔天開盤",
    "美台", "本機", "tested", verdict="SPY 5.2%/-55%（跌幅跟抱著一樣深）；台股 3.4%")
add("R08", MR, "KD 黃金交叉", "台灣常見", "K 在低檔上穿 D 買、高檔下穿賣", "前一條線已測", "台", "本機", "earlier",
    earlier="bt_traders.py", verdict="2022 後虧錢")
add("R09", MR, "季線負乖離 10% 買進", "台灣常見（乖離率）", "加權低於季線 10% 買，回到季線賣", "隔天開盤", "美台",
    "本機", "tested", verdict="在場不到 10% 時間，0050 版 4.9%")
add("R10", MR, "週一跌週二賣", "Quantified Strategies「Turnaround Tuesday」", "週一收黑收盤買、週二收盤賣",
    "收盤成交", "美台", "本機", "retest", earlier="bt_traders.py", verdict="成本加倍就虧；台股虧")

# ---------------- 波動度 ----------------
add("V01", VOL, "波動度目標", "Moreira & Muir (2017) Volatility-Managed Portfolios, JF",
    "持股比例＝目標波動／近期波動（原作可加槓桿）", "散戶版：20 日波動、上限 100%、差 10 點以上才調；SPY 15%、QQQ 20%、0050 15%",
    "美台", "本機", "tested", claim="同樣風險下報酬更高",
    verdict="QQQ 目標 15～25% 都贏抱著（10.7～12.0%，跌幅 -35～-51% vs -70%），^NDX 1995 起同樣；SPY 和台股只是降低跌幅、報酬變少")
add("V02", VOL, "VIX 高檔回落進場", "常見「VIX 30 以上恐慌買進」", "VIX>35 後回落提早買", "前一條線 N6 已測",
    "美台", "本機", "earlier", earlier="bt.py N6", verdict="事件 5～8 次，跌幅變深")
add("V03", VOL, "VIX 期限結構", "Volatility Made Simple 等部落格", "VIX < VIX3M（正價差）持 SPY，倒掛換現金",
    "^VIX3M 2007 起", "美", "Actions 抓 yfinance", "tested", verdict="2008 起 SPY 8.7%/-31%（抱 10.7%/-52%）、QQQ 11.9%/-44%；2022 後只 3.5～4.2%、一年換手 14 次。不成立")

# ---------------- 季節 ----------------
add("S01", SEAS, "Halloween（11～4 月才持有）", "Bouman & Jacobsen (2002) AER", "11 月～4 月持股，5～10 月現金",
    "月初收盤換", "美台", "本機", "tested", earlier="T1（只疊在正二上）", verdict="全部輸抱著")
add("S02", SEAS, "月底月初", "Ariel (1987)；Quantified Strategies", "月底最後幾天到月初前幾天持有", "前一條線已測",
    "美台", "本機", "earlier", earlier="bt.py N2/N3", verdict="效應弱、不穩")
add("S03", SEAS, "聖誕老人行情", "Yale Hirsch《Stock Trader's Almanac》", "12 月最後 5 個交易日＋1 月前 2 個交易日持有",
    "收盤成交", "美台", "本機", "tested", verdict="一年只在場 7 天，年化 2.4～2.6%；平均每天報酬比平常高，但不能當策略用")
add("S04", SEAS, "假日前一天", "Ariel (1990)", "只持有休市前一個交易日", "從交易日間隔判斷", "美台", "本機", "tested",
    verdict="美股 2022 後有效、之前沒有；台股虧")
add("S05", SEAS, "美國總統週期", "Hirsch《Stock Trader's Almanac》", "期中選舉年 10 月到大選前一年底持有", "收盤成交",
    "美台", "本機", "tested", verdict="只在場 30%，QQQ 7.4%；樣本只有 6 個週期")
add("S06", SEAS, "週一效應", "French (1980)", "避開週一", "前一條線（週一跌週二賣）", "美台", "本機", "earlier",
    earlier="bt_traders.py")
add("S07", SEAS, "農曆年前", "台灣常見「封關前紅包行情」", "農曆年前 5 天持有", "前一條線已測", "台", "本機", "earlier",
    earlier="bt_tw2.py T2", verdict="幾乎沒差")
add("S08", SEAS, "避開 9 月", "Hirsch《Stock Trader's Almanac》「九月是最差月份」", "9 月全月現金", "收盤成交",
    "美台", "本機", "tested", verdict="SPY 9.8%（抱 8.7%）、QQQ 12.2%（10.6%），1995 起指數也多 0.7～0.8 點；9 月平均 −0.5% vs 其他月 +1.0%，t≈−1.7（33 年，不到統計顯著）；台股反而少 1 點；跌幅沒變。效果小、不建議當規則")

# ---------------- 個股 ----------------
add("B01", STK, "Darvas 箱型", "Nicolas Darvas (1960)《How I Made $2,000,000 in the Stock Market》",
    "創 52 週新高的股票，3 天沒再創高定箱頂、3 天沒破低定箱底；突破箱頂買，跌破箱底賣", "台股全市場（含下市）",
    "台", "Actions 研究資料庫", "tested", verdict="10.2%/-47%（加大盤濾網 9.5%/-35%），一年 1,149 筆交易；輸 0050（21.1%）也輸股票池等權（12.8%）")
add("B02", STK, "O'Neil CAN SLIM", "William O'Neil《How to Make Money in Stocks》",
    "季 EPS 成長、年 EPS 成長、新高、強勢股、大盤多頭…", "沒有 EPS；台股用月營收年增當 C/A 代理", "台",
    "Actions 研究資料庫", "partial", verdict="13.9%/-54%，但 2016–21 只 5.3%、2022 後 25.4%，前後差太多；輸 0050。缺 EPS，只是營收代理")
add("B03", STK, "Minervini 趨勢樣板", "Mark Minervini (2013)《Trade Like a Stock Market Wizard》",
    "8 條：價 > 150 > 200 日線、200 日線上升 1 個月、50 > 150/200、價 > 50、離 52 週低 +30%、離高 25% 內、RS ≥ 70",
    "台股全市場；美股前一條線測過（S&P 500）", "台", "Actions 研究資料庫", "tested", earlier="美股研究線（research/us）", verdict="13.7%/-60%：2016–21 有 21.5%（略贏 0050 19.8%），2022 後只 4.9%；加大盤 200 日線反而 7.3%（濾網剛好錯過 2019、2020 反彈）。不穩")
add("B04", STK, "52 週新高動能", "George & Hwang (2004) JF", "買最接近 52 週高的股票", "台股；美股前一條線 H1",
    "台", "Actions 研究資料庫", "tested", earlier="bt_stocks.py H1（美股）", verdict="13.3%/-37%，比股票池等權（12.8%）多一點，輸 0050；一年換手 18 次")
add("B05", STK, "12-1 個月動能", "Jegadeesh & Titman (1993) JF", "買過去 12 個月（扣最近 1 個月）漲最多的一成，月換",
    "台股前 300 大成交", "台", "Actions 研究資料庫", "tested", verdict="8.3%/-54%，輸股票池等權；2022 後 1.6%。加大盤濾網更差（-0.6%）：檢查過，大盤跌破 200 日線的下個月股票池平均漲 2.9%，濾網剛好錯過反彈，不是程式錯")
add("B06", STK, "VCP 波動收縮", "Minervini", "波動逐次收縮後突破", "前一條線已測（美股、台股 6 型態）", "美台", "—",
    "earlier", earlier="research/us、網站 6 型態", verdict="嚴格版 26 年只 10 次；台股沒留下")
add("B07", STK, "低波動選股", "Baker, Bradley & Wurgler (2011)；低波動 ETF", "買波動最低的股票", "前一條線已測",
    "美台", "—", "earlier", earlier="bt_stocks.py L1、tw_stocks.py F1", verdict="跌幅小但報酬輸")
add("B08", STK, "高殖利率存股", "台灣存股族常見", "買殖利率最高的股票", "前一條線已測", "台", "—", "earlier",
    earlier="tw_stocks.py F2", verdict="4.9%，輸")
add("B09", STK, "道瓊狗股", "Michael O'Higgins (1991)《Beating the Dow》", "每年買道瓊 30 檔殖利率最高 10 檔",
    "缺歷年道瓊成份股和股利資料", "美", "缺", "no_data")
add("B10", STK, "神奇公式", "Joel Greenblatt (2005)《The Little Book That Beats the Market》", "資本報酬率＋盈餘殖利率排名",
    "缺財報資料", "美台", "缺", "no_data")
add("B11", STK, "Piotroski F-Score", "Piotroski (2000)", "9 項財報分數", "缺財報資料", "美台", "缺", "no_data")

# ---------------- 台股籌碼／基本面 ----------------
add("C01", TWC, "外資／法人連續買超", "台灣常見", "法人連買 N 天的股票", "網站舊研究已測（移除）", "台", "—", "earlier",
    earlier="網站 6 型態「法人連買」")
add("C02", TWC, "投信買超", "台灣常見「跟著投信」", "投信 20 日買超佔成交金額前 30", "前一條線已測", "台", "—",
    "earlier", earlier="tw_stocks.py F3", verdict="8.5%，輸")
add("C03", TWC, "月營收創新高", "台灣常見", "月營收創新高的股票", "網站現行唯一留下的個股型態", "台", "—", "earlier",
    earlier="網站回測")
add("C04", TWC, "除息後等填息", "PTT 存股板常見", "除息日買進，填息（回到除息前收盤）賣出，最多抱 60 天",
    "台股前 300 大成交、殖利率 ≥ 3%", "台", "Actions 研究資料庫", "tested", verdict="-4.9%/-48%，571 筆；殖利率 3% 以上的股票除息後常常 60 天內填不了息")
add("C05", TWC, "外資期貨未平倉", "台灣常見", "外資台指期淨空單減少時做多", "缺期交所資料", "台", "缺", "no_data")
add("C06", TWC, "融資餘額／融資維持率", "台灣常見「融資斷頭是底部」", "融資維持率低於 130～140% 買",
    "缺融資資料", "台", "缺", "no_data")
add("C07", TWC, "本益比河流圖", "台灣常見", "本益比在歷史低檔買", "缺本益比資料", "台", "缺", "no_data")

STATUS_ZH = {"tested": "這次測了", "retest": "重測（前一條線測過）", "earlier": "前一條線測過、沒重做",
             "todo": "還沒測", "no_data": "缺資料測不了", "partial": "只能部分測"}


def write_md(path):
    from collections import Counter
    cnt = Counter(e["status"] for e in E)
    lines = ["# 交易員公開策略清單（自動產生，請改 catalog.py）", "",
             f"共 {len(E)} 個。" + "、".join(f"{STATUS_ZH[k]} {v}" for k, v in cnt.items()), "",
             "比較基準：美股 2001 起 SPY 抱著 8.7%/-55%、QQQ 抱著 10.6%/-70%、QQQ 200 日線（網站現行）8.7%/-27%；"
             "台股 2016 起 0050 抱著 21.6%/-34%、網站現行 35.7%/-45.1%。數字＝年化/最大跌幅，含成本。", ""]
    cur = None
    for e in sorted(E, key=lambda x: (x["cat"], x["id"])):
        if e["cat"] != cur:
            cur = e["cat"]
            lines += [f"## {cur}", "", "| id | 策略 | 來源 | 原作規則 | 這裡怎麼測 | 狀態 | 結論 |", "|---|---|---|---|---|---|---|"]
        src = e["source"] + (f"（{e['url']}）" if e.get("url") else "")
        st = STATUS_ZH[e["status"]] + (f"；之前：{e['earlier']}" if e.get("earlier") else "")
        lines.append(f"| {e['id']} | {e['name']} | {src} | {e['rules']} | {e['impl']}（{e['market']}，{e['data']}） | {st} | {e.get('verdict') or ''} |")
    lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    json.dump(E, open(here / "catalog.json", "w"), ensure_ascii=False, indent=1)
    write_md(here / "CATALOG.md")
    from collections import Counter
    print(len(E), Counter(e["status"] for e in E))
