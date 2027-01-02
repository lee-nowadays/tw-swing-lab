<!-- 美股市場：標普 500 成分股算出來的寬度、類股、排行，加上利率、匯率和台灣公司的 ADR。每天美股收盤後算好 -->
<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">美股市場資料載入失敗：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk" :class="{ 'show-why': explain.on }">
    <TabBar :value="tab" :tabs="tabs" aria-label="美股市場分頁" @update:value="go" />
    <header class="head">
      <h1 :class="{ hide: tab !== 'ov' }">{{ tab === "ov" ? (full.on ? headline : headline.split("，")[0]) : tabs.find((t) => t[0] === tab)[1] }}</h1>
      <p class="muted">{{ md(D.date) }} 收盤</p>
      <NButton v-if="full.on && tab !== 'about' && tab !== 'etf'" text type="primary" class="whybtn" @click="explain.on = !explain.on">{{ explain.on ? "收起" : "更多數據" }}</NButton>
    </header>
    <UsStale :date="D.date" :fresh="D.fresh" />

    <p v-if="quiet && ['ov', 'br', 'mv'].includes(tab)" class="muted small quiet">{{ quiet }}</p>

    <section v-if="tab === 'ov'">
      <div class="tiles">
        <div v-for="x in idx" :key="x.id" class="tile"><div class="k">{{ x.name }}</div><div class="v">{{ N(x.close, 0) }}</div>
          <div class="d dots"><span :class="cls(x.ret1)">{{ S(x.ret1, 2) }}%</span><span>距 52 週高點 {{ N(x.from_high, 1) }}%</span><span v-if="x.date !== D.date">{{ md(x.date) }}</span></div></div>
        <div v-if="vix" class="tile"><div class="k">VIX 恐慌指數</div><div class="v">{{ N(vix.close, 1) }}</div><div class="d dots"><span>{{ VIX_WORD(vix.close) }}</span><span>較前日 {{ S(vix.chg, 1) }}</span><span v-if="vix.date !== D.date">{{ md(vix.date) }}</span></div></div>
        <div v-if="full.on" class="tile"><div class="k">站上 50 日線</div><div class="v">{{ N(last(B.above50), 0) }}%</div><div class="d">200 日線 {{ N(last(B.above200), 0) }}%・20 日線 {{ N(last(B.above20), 0) }}%</div></div>
        <div class="tile more"><div class="k">上漲 / 下跌家數</div><div class="v"><span class="pos">{{ N(last(B.adv), 0) }}</span> / <span class="neg">{{ N(last(B.dec), 0) }}</span></div>
          <div class="d">標普 500・上漲股票成交金額占 {{ N(last(B.up_volume_pct), 0) }}%</div></div>
        <div class="tile more"><div class="k">52 週新高 / 新低</div><div class="v">{{ N(last(B.new_high), 0) }} / {{ N(last(B.new_low), 0) }}</div><div class="d">標普 500，以收盤價計算</div></div>
        <div v-if="R" class="tile more"><div class="k">美國 10 年公債殖利率</div><div class="v">{{ N(last(R.y10), 2) }}%</div><div class="d">{{ rateDay }}・20 日 {{ pp(change(R.y10, 20)) }}</div></div>
        <div v-if="fx" class="tile more"><div class="k">美元兌台幣</div><div class="v">{{ N(fx.close, 2) }}</div><div class="d">{{ md(fx.date) }}・20 日 {{ S(fx.ret20, 1) }}%（正值代表台幣貶值）</div></div>
      </div>
      <div class="card"><h3>指數 ETF 報酬率比較</h3>
        <NTabs v-model:value="days" type="segment" size="small" class="opts"><NTab v-for="o in spans" :key="o[0]" :name="o[0]">{{ o[1] }}</NTab></NTabs>
        <p class="why">SPY 是市值加權，RSP 是一樣的成分股、每檔一樣重。RSP 明顯落後 SPY，代表漲幅集中在少數大型股。都含配息，{{ md(P.dates[0]) }}＝100。</p>
        <Legend :items="perfLines.map((x) => [x.n, x.c, x.dash])" />
        <LineBars :dates="P.dates" :height="260" :refs="[100]" :series="perfLines" :tfmt="(v) => `${S(v - 100, 1)}%`" />
        <p class="muted small perf"><span v-for="x in perfLines" :key="x.n">{{ x.n }} <b class="num" :class="cls(last(x.v) - 100)">{{ S(last(x.v) - 100, 1) }}%</b></span></p></div>
      <div v-if="full.on" class="grid2">
        <div class="card"><h3>站上均線的成分股比例</h3>
          <p class="why">用標普 500 目前的成分股回推，歷史數據會偏樂觀。</p>
          <Legend :items="[['20 日', 'var(--c1)'], ['50 日', 'var(--c2)'], ['200 日', 'var(--c5)']]" />
          <LineBars :dates="D.dates" :lo="0" :hi="100" :yfmt="pctAxis" :tfmt="pct0"
            :series="[{ n: '站上 20 日', c: 'var(--c1)', v: B.above20, sw: 1.5 }, { n: '站上 50 日', c: 'var(--c2)', v: B.above50 }, { n: '站上 200 日', c: 'var(--c5)', v: B.above200 }]" /></div>
        <div class="card"><h3>各類股站上 50 日線的股票比例</h3>
          <HeatMap :dates="D.sector_heat.dates" :rows="D.sector_heat.rows" :order="sectorOrder" /></div>
      </div>
      <div v-if="D.adr.length" class="card"><h3>台股 ADR</h3>
        <p class="why">ADR 在美股時段交易，台股收盤後的消息會先反映。折合台股價格用 {{ fx ? `${md(fx.date)} 匯率 ${N(fx.close, 2)}` : "匯率" }} 換算。溢價是常態，不代表台股隔天會補漲。</p>
        <SortTable :cols="adrCols" :rows="D.adr" />
        <p v-if="tsm" class="why">台積電 TSM：{{ adrText(tsm) }}。</p></div>
    </section>

    <section v-if="tab === 'br'">
      <div class="grid2">
        <div class="card"><h3>騰落線</h3><p class="why">上漲家數減下跌家數的累計。指數創新高但騰落線未創新高，代表由少數大型股撐盤。</p>
          <LineBars :dates="D.dates" :series="[{ n: '騰落線', c: 'var(--c1)', v: B.ad_line }]" :tfmt="(v) => N(v, 0)" :extra="(i) => `當天上漲 ${B.adv[i]}、下跌 ${B.dec[i]}`" /></div>
        <div class="card"><h3>52 週新高、新低家數</h3><p class="why">用收盤價計算。新低家數暴增常出現在恐慌賣壓。</p>
          <Legend :items="[['新高', 'var(--up)'], ['新低', 'var(--down)']]" />
          <LineBars :dates="D.dates" zero :yfmt="absAxis" :tfmt="(v) => `${N(Math.abs(v), 0)} 家`"
            :series="[{ n: '新高', type: 'bar', c: 'var(--up)', v: B.new_high }, { n: '新低', type: 'bar', c: 'var(--down)', v: B.new_low.map((v) => (v == null ? null : -v)) }]" /></div>
        <div class="card"><h3>McClellan 擺盪指標</h3><p class="why">漲跌家數的短中期動能差，正值代表市場寬度轉強。</p>
          <LineBars :dates="D.dates" zero :series="[{ n: 'McClellan', type: 'bar', c: upDown, v: B.mcclellan }]" /></div>
        <div class="card"><h3>上漲股票成交金額占比</h3><p class="why">當天上漲股票的成交金額占總成交金額多少。</p>
          <LineBars :dates="D.dates" :lo="0" :hi="100" :refs="[90, 10]" :yfmt="pctAxis" :tfmt="pct0" :series="[{ n: '上漲股票成交金額占比', type: 'bar', c: 'var(--c1)', v: B.up_volume_pct }]" /></div>
        <div v-if="L.SPY" class="card"><h3>SPY 與 200 日線</h3>
          <Legend :items="[['SPY', 'var(--c1)'], ['200 日線', 'var(--muted)']]" />
          <LineBars :dates="D.dates" :tfmt="(v) => N(v, 2)" :series="[{ n: 'SPY', c: 'var(--c1)', v: L.SPY.close }, { n: '200 日線', c: 'var(--muted)', v: L.SPY.ma200, sw: 1.5 }]" /></div>
        <div v-if="L.QQQ" class="card"><h3>QQQ 與 200 日線</h3>
          <Legend :items="[['QQQ', 'var(--c1)'], ['200 日線', 'var(--muted)']]" />
          <LineBars :dates="D.dates" :tfmt="(v) => N(v, 2)" :series="[{ n: 'QQQ', c: 'var(--c1)', v: L.QQQ.close }, { n: '200 日線', c: 'var(--muted)', v: L.QQQ.ma200, sw: 1.5 }]" /></div>
        <div class="card"><h3>距 52 週高點跌幅</h3>
          <Legend :items="ddLines.map((x) => [x.n, x.c])" />
          <LineBars :dates="D.dates" :hi="0" :yfmt="pctAxis" :tfmt="(v) => `${N(v, 1)}%`" :series="ddLines" /></div>
        <div v-if="vix" class="card"><h3>VIX 恐慌指數</h3><p class="why">由標普 500 選擇權價格計算的未來 30 日預期波動率。20 以上偏高，30 以上是恐慌。</p>
          <LineBars :dates="vix.dates" :refs="[20, 30]" :series="[{ n: 'VIX', c: 'var(--c2)', v: vix.v }]" /></div>
      </div>
    </section>

    <section v-if="tab === 'sec'">
      <div class="card"><h3>11 大類股</h3>
        <p class="why">每格左邊是類股 ETF（市值加權），右邊是成分股中位數。</p>
        <p class="why">差很多代表是少數大型股帶動。5 日以上含配息。點欄位名稱可以排序，點類股可以看個股。</p>
        <SortTable :cols="secCols" :rows="D.sectors" :sort="2" /></div>
      <div v-if="full.on" class="card"><h3>各類股站上 50 日線的股票比例</h3><HeatMap :dates="D.sector_heat.dates" :rows="D.sector_heat.rows" :order="sectorOrder" /></div>
    </section>

    <section v-if="tab === 'mv'">
      <p v-if="D.suspect.length" class="stale-line">{{ D.suspect.join("、") }} 單日漲跌幅異常，可能是股票分割，確認前先不列入。</p>
      <div class="grid2">
        <div class="card"><h3>漲幅排行</h3><SortTable :cols="[...mvCols, toCol]" :rows="M.up" /></div>
        <div class="card"><h3>跌幅排行</h3><SortTable :cols="[...mvCols, toCol]" :rows="M.down" /></div>
        <div v-if="full.on" class="card"><h3>爆量</h3><p class="why">成交金額是前 20 日平均的 2 倍以上，而且漲跌幅超過 3%，財報公布後很常見。</p>
          <SortTable v-if="M.spikes.length" :cols="[...mvCols, { h: '量比', g: (x) => x.spike, f: (v) => `${N(v, 1)}×` }]" :rows="M.spikes" :sort="4" />
          <p v-else class="muted">{{ md(D.date) }} 沒有符合條件的股票。</p></div>
        <div class="card"><h3>成交金額排行</h3><SortTable :cols="[...mvCols, toCol]" :rows="M.turnover_top" /></div>
      </div>
      <div v-if="full.on" class="card"><h3>近半年強勢股（漲幅前 10%）</h3>
        <p class="why">共 {{ D.leaders.n }} 檔，{{ N(D.leaders.above50, 0) }}% 站上 50 日線。類股分布：{{ leaderMix }}。近半年不含最近一週。</p>
        <p class="why">只供參考，不是買進建議：強勢股輪動策略回測，2010～2021 年報酬率低於 SPY，2022 年後最大跌幅 46%。</p>
        <SortTable :cols="[...mvCols, { h: '近半年\n漲跌%', g: (x) => x.mom, f: (v) => S(v, 0), c: cls }]" :rows="D.leaders.top" :sort="4" /></div>
    </section>

    <section v-if="tab === 'etf'">
      <Loading v-if="!etfs && !etfErr" />
      <p v-else-if="etfErr" class="card error">{{ etfErr }} <NButton size="small" @click="loadEtfs">再試一次</NButton></p>
      <template v-else>
        <div v-for="g in etfs" :key="g.name" class="card"><h3>{{ g.name }}</h3>
          <p v-if="g.name === '槓桿'" class="muted small">每天重設倍數，盤整時淨值會耗損；長期報酬率不會剛好是指數的倍數。</p>
          <SortTable :cols="etfCols" :rows="g.rows" /></div>
      </template>
    </section>

    <section v-if="tab === 'rt'">
      <p v-if="!R" class="card">美國公債殖利率更新失敗。</p>
      <div class="grid2">
        <template v-if="R">
          <div class="card"><h3>美國公債殖利率</h3><p class="why">美國財政部每天公布。10 年期殖利率上升，通常對高本益比的科技股不利。</p>
            <Legend :items="[['3 個月', 'var(--c3)'], ['2 年', 'var(--c2)'], ['10 年', 'var(--c1)'], ['30 年', 'var(--c5)']]" />
            <LineBars :dates="R.dates" :yfmt="(v) => `${N(v, 1)}%`" :tfmt="(v) => `${N(v, 2)}%`"
              :series="[{ n: '3 個月', c: 'var(--c3)', v: R.m3, sw: 1.5 }, { n: '2 年', c: 'var(--c2)', v: R.y2 }, { n: '10 年', c: 'var(--c1)', v: R.y10 }, { n: '30 年', c: 'var(--c5)', v: R.y30, sw: 1.5 }]" />
            <p class="muted small">{{ rateDay }}：3 個月 {{ N(last(R.m3), 2) }}%、2 年 {{ N(last(R.y2), 2) }}%、10 年 {{ N(last(R.y10), 2) }}%、30 年 {{ N(last(R.y30), 2) }}%</p></div>
          <div class="card"><h3>10 年期與 2 年期利差</h3><p class="why">負值叫殖利率倒掛，過去常出現在景氣衰退之前，但會早多久不一定，也可能不準。</p>
            <LineBars :dates="R.dates" zero :tfmt="(v) => pp(v)" :series="[{ n: '10 年期與 2 年期利差', c: 'var(--c1)', v: curve }]" />
            <p class="muted small">目前 {{ pp(last(curve)) }}，{{ curveWord(last(curve)) }}。</p></div>
        </template>
        <div v-if="fx" class="card"><h3>美元兌台幣　{{ N(fx.close, 2) }}</h3><p class="why">用台幣投資美股時，匯率會影響損益：台幣升值（線往下）會有匯兌損失。</p>
          <LineBars :dates="fx.dates" :tfmt="(v) => N(v, 2)" :series="[{ n: '美元兌台幣', c: 'var(--c1)', v: fx.v }]" />
          </div>
      </div>
    </section>

    <section v-if="tab === 'about'">
      <div class="card"><h3>這頁的資料</h3>
        <ul class="list">
          <li>有標普 500、那斯達克 100 共 {{ N(D.n_stocks, 0) }} 檔，還有常用 ETF 和四檔台股 ADR。</li>
          <li>價格：Yahoo Finance，每天美股收盤後更新一次（台灣時間早上），不是即時報價。收到的成分股不到 95% 就不更新，保留上一次的資料並標日期。</li>
          <li>公債殖利率：美國財政部。成分股名單：維基百科的標普 500、那斯達克 100 成分股表。</li>
          <li>價格、均線、52 週高點和 1 日漲跌幅用收盤價（已還原分割，未還原配息）；5 日以上漲跌幅、RS、Beta 用還原股價。</li>
          <li>市場寬度用標普 500 目前的成分股回推，歷史數據會偏樂觀。</li>
          <li>類股用標普 11 大分類；只在那斯達克 100 的個股用交易所分類，可能有一點不同。漲跌顏色照台股習慣：紅漲綠跌。</li>
          <li v-if="D.missing.length">沒有 {{ md(D.date) }} 收盤價，先不列入：{{ D.missing.join("、") }}。</li>
          <li v-for="n in D.fresh.notes" :key="n">{{ n }}。</li>
          <li>季財報、財報日期：Yahoo，可能晚幾週，財報日期多半是預估。放空餘額：FINRA，每月兩次，結算後約一週多公布。</li>
          <li>沒有提供：即時和盤前盤後報價、分析師預估。</li>
          <li>資料更新時間：{{ twTime(D.computed_at) }}（台灣時間）。</li>
        </ul></div>
    </section>
    <Terms :keys="['RS', 'Beta', '量比', '乖離率', '最大跌幅', '騰落線', 'McClellan', '200 日線']" v-if="full.on" />
  </div>
</template>

<script setup>
import { NButton, NTab, NTabs } from "naive-ui";
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../api.js";
import { full } from "../full.js";
import { explain } from "../explain.js";
import Loading from "../components/Loading.vue";
import Terms from "../components/Terms.vue";
import HeatMap from "../components/market/HeatMap.vue";
import Legend from "../components/market/Legend.js";
import LineBars from "../components/market/LineBars.vue";
import SortTable from "../components/market/SortTable.vue";
import TabBar from "../components/market/TabBar.vue";
import UsStale from "../components/market/UsStale.vue";
import { getUsScreener } from "../components/market/data.js";
import { N, S, cls, last, md } from "../components/market/fmt.js";
import { VIX_WORD, adrText, change, curveWord, pp, quietText, spDay, spread, usHeadline } from "../us.js";

const route = useRoute(), router = useRouter();
// 跟台股一樣：他看的三頁，其他是 Claude 看的（full.js）；ETF 在選股就有
const tabs = [["ov", "總覽"], ["sec", "類股"], ["mv", "排行"],
  ...(full.on ? [["br", "市場寬度"], ["etf", "ETF"], ["rt", "利率和匯率"], ["about", "說明"]] : [])];
const tab = computed(() => (tabs.some((t) => t[0] === route.query.tab) ? route.query.tab : "ov"));
const go = (t) => router.replace({ query: t === "ov" ? {} : { tab: t } });

const loading = ref(true), error = ref(""), D = ref(null);
async function load() {
  loading.value = true; error.value = "";
  try { D.value = await api.get("/us/dashboard"); } catch (e) { error.value = e.message; } finally { loading.value = false; }
}
onMounted(load);

const B = computed(() => D.value.breadth), L = computed(() => D.value.lines), M = computed(() => D.value.movers), R = computed(() => D.value.rates);
const X = computed(() => D.value.indexes);
const idx = computed(() => ["^GSPC", "^IXIC", "^SOX", "^DJI"].filter((k) => X.value[k]).map((k) => ({ id: k, ...X.value[k] })));
const vix = computed(() => X.value["^VIX"]), fx = computed(() => X.value["TWD=X"]);
const headline = computed(() => usHeadline(spDay(D.value), last(B.value.above50)));
const quiet = computed(() => quietText(D.value.volume_x, D.value.date)), tsm = computed(() => D.value.adr.find((a) => a.id === "TSM"));
const spans = [["60", "近 3 個月"], ["120", "近半年"], ["250", "近 1 年"]];
const days = ref("250");
const P = computed(() => D.value.perf[days.value] || Object.values(D.value.perf).at(-1));
const perfLines = computed(() => [["SPY", "標普 500（SPY）", "var(--c1)"], ["RSP", "標普 500 等權重（RSP）", "var(--c2)"], ["QQQ", "那斯達克 100（QQQ）", "var(--c5)", "9 3"], ["IWM", "小型股（IWM）", "var(--c3)", "4 3"]]
  .filter(([k]) => P.value[k]).map(([k, n, c, dash]) => ({ n, c, dash, v: P.value[k] })));
const ddLines = computed(() => [["SPY", "var(--c1)"], ["QQQ", "var(--c2)"], ["IWM", "var(--c3)"]].filter(([k]) => L.value[k]).map(([k, c]) => ({ n: k, c, v: L.value[k].dd })));
const sectorOrder = computed(() => D.value.sectors.slice().sort((a, b) => b.share - a.share).map((s) => s.ind));
const leaderMix = computed(() => Object.entries(D.value.leaders.mix).slice(0, 5).map(([k, v]) => `${k} ${v}`).join("、"));
const curve = computed(() => spread(R.value?.y10, R.value?.y2));
const rateDay = computed(() => (R.value ? md(R.value.dates.at(-1)) : ""));
const twTime = (s) => (s ? new Date(s).toLocaleString("sv-SE", { timeZone: "Asia/Taipei" }).slice(0, 16) : "—");

const upDown = (v) => (v >= 0 ? "var(--up)" : "var(--down)");
const pctAxis = (v) => `${v}%`.replace("-", "−"), pct0 = (v) => `${N(v, 0)}%`, absAxis = (v) => N(Math.abs(v), 0);
const two = (k, d = 1) => (v, x) => [[S(x[k][0], d), cls(x[k][0])], ...(explain.on ? [[S(x[k][1], d), cls(x[k][1])]] : [])];
const secCols = [
  { h: "類股", l: 1, g: (x) => x.ind, to: (x) => ({ path: "/us/screen", query: { ind: x.ind } }) },
  { h: "成交\n比重%", g: (x) => x.share, f: (v) => N(v, 1) },
  { h: "1日\n漲跌%", g: (x) => x.r1[0], f: two("r1") }, { h: "5日\n漲跌%", g: (x) => x.r5[0], f: two("r5") }, { h: "20日\n漲跌%", g: (x) => x.r20[0], f: two("r20") },
  { h: "60日\n漲跌%", full: true, g: (x) => x.r60[0], f: two("r60") }, { h: "近1年\n漲跌%", full: true, g: (x) => x.r250[0], f: two("r250") },
  { h: "站上\n50日線%", full: true, g: (x) => x.above50, f: (v) => N(v, 0) }, { h: "站上\n200日線%", full: true, g: (x) => x.above200, f: (v) => N(v, 0) },
  { h: "52週\n新高/新低", full: true, g: (x) => x.nh - x.nl, f: (v, x) => `${x.nh} / ${x.nl}` }, { h: "檔數", full: true, g: (x) => x.n },
].filter((c) => full.on || !c.full); // full: true＝Claude 看的（full.js）
const nameCol = { h: "股票", l: 1, g: (x) => x.id, f: (v, x) => [[x.name || x.id, "nm"], [x.id, "sid"]], to: (x) => `/us/stock/${x.id}`, td: "stack" };
const mvCols = [nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind }, { h: "收盤\nUS$", g: (x) => x.close, f: (v) => N(v, 2) }, { h: "1日\n漲跌%", g: (x) => x.ret, f: (v) => S(v, 1), c: cls }];
const toCol = { h: "成交金額\n億美元", g: (x) => x.to, f: (v) => N(v, 1) };
const adrAll = [{ ...nameCol, h: "ADR" }, { h: "收盤\nUS$", g: (x) => x.close, f: (v) => N(v, 2) }, { h: "溢價率%", g: (x) => x.premium, f: (v) => S(v, 1) }, { h: "折合台股\nNT$", g: (x) => x.twd, f: (v) => N(v, 1) },
  { h: "台股收盤\nNT$", g: (x) => x.tw_close, f: (v, x) => (v == null ? "—" : `${N(v, v < 100 ? 2 : 0)}（${md(x.tw_date)}）`) }];
const adrCols = computed(() => adrAll.filter((c) => c.h !== "溢價率%" || D.value.adr.some((x) => x.premium != null))); // 整欄沒有數字就不列

// ETF 分頁：從選股表挑出 ETF，照分類排
const etfs = ref(null), etfErr = ref("");
function loadEtfs() {
  etfErr.value = "";
  getUsScreener().then((s) => {
    const m = new Map();
    for (const x of s.rows.filter((y) => y.etf)) { const g = x.ind.replace("ETF・", ""); m.set(g, [...(m.get(g) || []), x]); }
    etfs.value = [...m].map(([name, rows]) => ({ name, rows }));
  }).catch((e) => { etfErr.value = `ETF 資料載入失敗：${e.message}`; });
}
watch(tab, (t) => { if (t === "etf" && !etfs.value) loadEtfs(); }, { immediate: true });
const pc = (k, h, d = 1) => ({ h, g: (x) => x[k], f: (v) => S(v, d), c: cls });
const etfCols = [{ h: "ETF", l: 1, g: (x) => x.id, f: (v, x) => [[x.id, "nm"], [x.n, "sid"]], to: (x) => `/us/stock/${x.id}`, td: "stack" }, { h: "收盤\nUS$", g: (x) => x.c, f: (v) => N(v, 2) },
  pc("r1", "1日\n漲跌%", 2), pc("r20", "20日\n漲跌%"), pc("r60", "60日\n漲跌%"), pc("r250", "近1年\n漲跌%"), { ...pc("d200", "200日線\n乖離率%") }, { h: "年化\n波動率%", g: (x) => x.vol, f: (v) => N(v, 0) }];
</script>

<style scoped>
.head h1 { margin: 8px 0 4px; }
.head p { margin: 0 0 8px; }
.perf { display: flex; flex-wrap: wrap; gap: 4px 16px; margin: 8px 0 0; }
.quiet { margin: 0 0 10px; }
.small { font-size: var(--fs-small); }
</style>
