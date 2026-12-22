<template>
  <div class="mk" :class="{ 'show-why': explain.on }">
    <form class="find" role="search" @submit.prevent="jump()">
      <StockPicker v-model="q" label="找股票" placeholder="輸入代號或名稱，例如 2330、台積電" @pick="jump($event)" />
      <NButton type="primary" attr-type="submit">看</NButton>
    </form>

    <!-- 沒指定股票：自選股一覽 -->
    <template v-if="!id">
      <div class="card">
        <h3>自選股</h3>
        <WatchGroups />
        <p class="why">在選股表或個股頁點 ☆ 加進現在這一組。數字是最近一個交易日收盤。</p>
        <Loading v-if="!scr && !scrErr" />
        <p v-else-if="scrErr" class="error">{{ scrErr }}</p>
        <p v-else-if="!watchRows.length" class="muted">還沒有自選股。可以從<RouterLink to="/screen?p=strong">選股的強勢股</RouterLink>開始挑。</p>
        <SortTable v-else :cols="watchCols" :rows="watchRows" :sort="2" :row-key="(r) => r.id" />
      </div>
    </template>

    <template v-else>
      <Loading v-if="loading" />
      <div v-else-if="usId" class="card">個股頁目前只有台股。{{ id }} 是美股，走勢和規則狀態在「我的」→<RouterLink to="/details">策略回測</RouterLink>的美股那一段。</div>
      <div v-else-if="error" class="card error">{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
      <template v-else-if="D">
        <header class="head">
          <h1>{{ D.id }} {{ D.name }}
            <button class="star" :class="{ on: watched }" :aria-label="watched ? `移出「${watch.name}」` : `加入「${watch.name}」`" @click="toggle">{{ watched ? "★" : "☆" }}</button>
            <span v-if="inGroups.length" class="ingroups">在{{ inGroups.map((x) => `「${x}」`).join("") }}</span></h1>
          <NButton text type="primary" class="whybtn" @click="explain.on = !explain.on">{{ explain.on ? "收起" : "看更多數字和說明" }}</NButton>
          <p class="muted">{{ D.ind }}・{{ D.date }} 收盤 <b class="price">{{ N(lastBar.raw, 2) }}</b>
            <span :class="cls(M.r1)">{{ S(M.r1, 2) }}%</span>
            <template v-if="D.ind && D.ind !== '未分類'">・<RouterLink :to="{ path: '/screen', query: D.ind === 'ETF' ? { ind: D.ind, etf: 1 } : { ind: D.ind } }">{{ D.ind === 'ETF' ? '在選股表看其他 ETF' : '在選股表看同產業' }}</RouterLink></template></p>
        </header>

        <StaleNote :date="D.date" what="這檔的資料" />
        <!-- 你持有這檔：股數、成本、市值、賺賠（使用者 12/22：個股頁先看到自己的） -->
        <RouterLink v-if="mine" to="/holdings" class="card mine">
          <span class="muted">你持有</span>
          <span class="num">{{ sharesText(mine.shares) }}・成本 {{ N(mine.cost, 2) }}</span>
          <strong class="num">NT${{ Math.round(mine.value).toLocaleString("zh-TW") }}</strong>
          <span v-if="mine.pnl != null" class="num" :class="cls(mine.pnl)">{{ signedMoney(mine.pnl) }}（{{ S(mine.ret * 100, 1) }}%）</span>
        </RouterLink>
        <div class="tiles">
          <div class="tile"><div class="k">報酬 20 / 60 / 120 日</div>
            <div class="v"><span :class="cls(M.r20)">{{ R(M.r20) }}</span> / <span :class="cls(M.r60)">{{ R(M.r60) }}</span> / <span :class="cls(M.r120)">{{ R(M.r120) }}</span><small>%</small></div>
            <div class="d">5 日 <span :class="cls(M.r5)">{{ S(M.r5, 1) }}%</span></div></div>
          <div class="tile more"><div class="k">相對強弱 RS</div><div class="v">{{ N(M.rs, 0) }}</div>
            <div class="d">{{ rsText }}</div></div>
          <div class="tile"><div class="k">距 52 週高點</div><div class="v">{{ M.h52 == null ? "—" : `${N(M.h52, 1)}%` }}</div>
            <div class="d">50 日線 <span :class="cls(M.d50)">{{ S(M.d50, 1) }}%</span>・200 日線 <span :class="cls(M.d200)">{{ S(M.d200, 1) }}%</span></div></div>
          <div class="tile more"><div class="k">波動 / Beta</div><div class="v">{{ N(M.vol, 0) }}% / {{ N(M.beta, 2) }}</div>
            <div class="d">{{ betaText }}</div></div>
          <div class="tile more"><div class="k">日均成交值（20 日）</div><div class="v">{{ N(M.to, M.to >= 10 ? 0 : 1) }} 億</div>
            <div class="d">今天是均量的 {{ N(M.vr, 1) }} 倍</div></div>
          <div v-if="M.f5 != null" class="tile"><div class="k">外資 / 投信 5 日（億）</div>
            <div class="v"><span :class="cls(M.f5)">{{ S(M.f5, 1) }}</span> / <span :class="cls(M.t5)">{{ S(M.t5, 1) }}</span></div>
            <div class="d">外資{{ streak(M.fs) }}・投信{{ streak(M.ts) }}</div></div>
          <div v-if="M.rv != null" class="tile more"><div class="k">月營收年增</div><div class="v" :class="cls(M.ry)">{{ S(M.ry, 1) }}%</div>
            <div class="d">{{ revLatest?.ym }}・月增 <span :class="cls(M.rm)">{{ S(M.rm, 1) }}%</span><template v-if="M.rh">・12 個月新高</template></div></div>
        </div>

        <div class="card">
          <h3>股價與均線</h3>
          <p class="why">還原權值（除權息調整過）的收盤價。均線往上、股價在線上，是趨勢還在的樣子。</p>
          <Legend :items="[['收盤', 'var(--text)'], ['20 日線', 'var(--c2)'], ['50 日線', 'var(--c1)'], ['200 日線', 'var(--c5)']]" />
          <LineBars :dates="dates" :height="260" :series="[
            { n: '收盤', c: 'var(--text)', v: col('c'), sw: 1.6 },
            { n: '20 日線', c: 'var(--c2)', v: col('ma20'), sw: 1.4 },
            { n: '50 日線', c: 'var(--c1)', v: col('ma50'), sw: 1.4 },
            { n: '200 日線', c: 'var(--c5)', v: col('ma200'), sw: 1.4 }]" :tfmt="(v) => N(v, 2)" />
          <LineBars :dates="dates" :height="110" zero :series="[{ n: '成交值（億）', type: 'bar', c: 'var(--muted)', v: col('to') }]"
            :tfmt="(v) => N(v, 2)" />
        </div>

        <div class="grid2">
          <div class="card">
            <h3>相對大盤</h3>
            <p class="why">股價除以加權指數（兩邊都不含股息），一年前＝100。往上代表比大盤強。</p>
            <LineBars :dates="dates" :height="200" :refs="[100]" :series="[{ n: '相對大盤', c: 'var(--c1)', v: col('rel') }]" />
          </div>
          <div class="card">
            <h3>法人累計買賣超（億元）</h3>
            <p class="why">從 {{ md(flowDates[0]) }} 起累計。線一路往上＝持續在買。</p>
            <p v-if="!D.flows.length" class="muted">沒有這檔的法人資料。</p>
            <template v-else>
              <Legend :items="[['外資', 'var(--c1)'], ['投信', 'var(--c2)'], ['自營商', 'var(--c3)']]" />
              <LineBars :dates="flowDates" :height="200" zero :series="[
                { n: '外資', c: 'var(--c1)', v: cum('f') }, { n: '投信', c: 'var(--c2)', v: cum('t') },
                { n: '自營商', c: 'var(--c3)', v: cum('dl') }]" :tfmt="(v) => S(v, 2)" />
            </template>
          </div>
        </div>

        <div v-if="D.credit && D.credit.length" class="card more-card">
          <h3>融資、融券、借券賣出</h3>
          <p class="why">{{ creditLine }}</p>
          <p v-if="crGap" class="why">中間有一段日子沒抓到資料，圖上那段是空的（線斷開），不是融資突然變多或變少。</p>
          <div class="grid2">
            <div><Legend :items="[['融資（張）', 'var(--c1)'], ['融券（張）', 'var(--c2)']]" />
              <Few :dates="crDates" :values="[crCol('m'), crCol('s')]" :names="['融資', '融券']" :fmt="(v) => `${N(v, 0)} 張`" :need="20">
                <LineBars :dates="crDates" :height="180" :tfmt="(v) => `${N(v, 0)} 張`" :extra="(i) => crExtra(i)"
                  :series="[{ n: '融資', c: 'var(--c1)', v: crCol('m') }, { n: '融券', c: 'var(--c2)', v: crCol('s') }]" /></Few></div>
            <div><Legend :items="[['借券賣出餘額（張）', 'var(--c5)']]" />
              <Few :dates="crDates" :values="[crCol('l')]" :names="['借券賣出']" :fmt="(v) => `${N(v, 0)} 張`" :need="20">
                <LineBars :dates="crDates" :height="180" :tfmt="(v) => `${N(v, 0)} 張`"
                  :series="[{ n: '借券賣出', c: 'var(--c5)', v: crCol('l') }]" /></Few></div>
          </div>
        </div>

        <div v-if="D.revenue.length" class="card">
          <h3>月營收</h3>
          <p class="why">長條是每月營收（億元），下面是年增率。年增連續往上、營收創新高，是基本面在加速。</p>
          <LineBars :dates="revDates" :height="180" zero :xfmt="ymShort" :series="[{ n: '營收（億）', type: 'bar', c: 'var(--c1)', v: D.revenue.map((x) => x.rev) }]"
            :tfmt="(v) => N(v, 2)" />
          <LineBars :dates="revDates" :height="130" zero :xfmt="ymShort" :series="[{ n: '年增 %', type: 'bar', c: (v) => (v >= 0 ? 'var(--up)' : 'var(--down)'), v: D.revenue.map((x) => x.yoy) }]"
            :tfmt="(v) => `${S(v, 1)}%`" />
          <SortTable :cols="revCols" :rows="D.revenue.slice(-12).reverse()" />
        </div>

        <div class="card more-card">
          <h3>同產業比較：{{ D.ind }}</h3>
          <p class="why">同產業成交值最大的 30 檔，這一檔標底色。</p>
          <SortTable :cols="peerCols" :rows="D.peers" :sort="3" :row-key="(r) => r.id" :row-class="(r) => (r.id === D.id ? 'me' : '')" max-height="60vh" />
        </div>

        <div v-if="D.picks.length" class="card">
          <h3>策略選過這檔</h3>
          <ul class="list">
            <li v-for="p in D.picks" :key="p.date">{{ p.date }}：{{ p.reason }}（收盤 {{ N(p.close, 2) }}，停損 {{ N(p.stop, 2) }}）</li>
          </ul>
        </div>
      </template>
    </template>
      <Terms :keys="['Beta', 'RS', '融資', '融券', '借券', '200 日線']" />
  </div>
</template>

<script setup>
import { NButton, useMessage } from "naive-ui";
const message = useMessage();
import { computed, onMounted, ref, watch as vwatch } from "vue";
import { explain } from "../explain.js";
import { useRoute, useRouter } from "vue-router";
import { api } from "../api.js";
import Loading from "../components/Loading.vue";
import LineBars from "../components/market/LineBars.vue";
import SortTable from "../components/market/SortTable.vue";
import Legend from "../components/market/Legend.js";
import Few from "../components/market/Few.vue";
import { accumText } from "../freshness.js";
import { N, S, cls, md } from "../components/market/fmt.js";
import { getScreener, groupsOf, loadWatch, toggleWatch, watch } from "../components/market/data.js";
import Terms from "../components/Terms.vue";
import StaleNote from "../components/StaleNote.vue";
import WatchGroups from "../components/WatchGroups.vue";
import StockPicker from "../components/StockPicker.vue";
import { amounts, sharesText, signedMoney } from "../holdings.js";
import { loadSettings, settings } from "../settings.js";

// 報酬：10% 以內留一位小數，免得 -0.1 變成 -0
const R = (x) => S(x, x != null && Math.abs(x) < 10 ? 1 : 0);
const route = useRoute();
const router = useRouter();
const id = computed(() => route.params.id || "");

const q = ref("");
function jump(hit) {
  const sid = hit?.stock_id || q.value;
  if (!sid) return;
  router.push(`/stock/${String(sid).toUpperCase()}`);
  q.value = "";
}
// 你登記的這檔（同代號幾筆合起來）
const held = ref([]);
const mine = computed(() => {
  const rows = held.value.filter((h) => String(h.stock_id).toUpperCase() === String(id.value).toUpperCase());
  if (!rows.length || !D.value) return null;
  const close = lastBar.value?.raw ?? rows[0].close;
  const shares = rows.reduce((s, h) => s + h.shares, 0);
  const withCost = rows.filter((h) => h.cost != null);
  const cs = withCost.reduce((s, h) => s + h.shares, 0);
  const cost = cs ? withCost.reduce((s, h) => s + h.cost * h.shares, 0) / cs : null;
  const a = amounts({ stock_id: id.value, shares, cost, close }, settings.fee_discount);
  return { shares, cost, value: a.value ?? 0, pnl: a.pnl, ret: a.ret };
});

const loading = ref(false);
const error = ref("");
const D = ref(null);
// 美股代號（英文開頭）：不打 /api/stock（後端只有台股），直接說去哪裡看
const usId = computed(() => /^[A-Za-z]/.test(id.value || ""));
async function load() {
  if (!id.value || usId.value) { D.value = null; error.value = ""; return; }
  loading.value = true; error.value = ""; D.value = null;
  try { D.value = await api.get(`/stock/${encodeURIComponent(id.value)}`); }
  catch (e) { error.value = `讀不到 ${id.value}：${e.message}`; }
  finally { loading.value = false; }
}
vwatch(id, load);

const scr = ref(null);
const scrErr = ref("");
onMounted(() => {
  load();
  loadSettings();
  api.get("/holdings").then((r) => (held.value = r)).catch(() => {});
  loadWatch().catch(() => {});
  getScreener().then((s) => (scr.value = s)).catch((e) => (scrErr.value = `讀不到選股表：${e.message}`));
});

const watched = computed(() => watch.ids.includes(id.value));
const inGroups = computed(() => groupsOf(id.value));
const toggle = () => toggleWatch(id.value).catch((e) => message.error(`自選沒存成功：${e.message}`));

const M = computed(() => D.value?.metrics || {});
const lastBar = computed(() => D.value.bars.at(-1));
const dates = computed(() => D.value.bars.map((b) => b.d));
const col = (k) => D.value.bars.map((b) => b[k]);
const flowDates = computed(() => D.value.flows.map((x) => x.d));
const cum = (k) => { let s = 0; return D.value.flows.map((x) => (s += x[k] || 0)); };
const crDates = computed(() => D.value.credit.map((x) => x.d));
const crCol = (k) => D.value.credit.map((x) => x[k]);
const crExtra = (i) => { const x = D.value.credit[i]; return x.mu == null ? "" : `融資使用率 ${N(x.mu, 1)}%`; };
// 資料中間斷掉（後端已經把沒資料的交易日填成空的）
const crGap = computed(() => {
  const c = D.value.credit;
  const first = c.findIndex((x) => x.m != null || x.l != null);
  return first >= 0 && c.slice(first).some((x) => x.m == null && x.l == null);
});
// 5 天變化：後端照日期找「5 個交易日前那一天」，那天沒資料就是「—」，不會往回多數幾筆
const creditLine = computed(() => {
  const c = D.value.credit;
  const a = [...c].reverse().find((x) => x.m != null || x.l != null);
  if (!a) return "還沒有這檔的融資券資料。";
  const g = D.value.credit_chg5;
  const run = D.value.credit_run;
  const d = (k) => (g && g[k] != null ? S(g[k], 0) : "—");
  const ssr = a.m >= 100 && a.s != null ? `，券資比 ${N(a.s / a.m * 100, 1)}%` : "";
  const wait = !g && run != null && run < 6 ? `5 天變化${accumText(run, 6)}。` : "";
  return `${a.d}：融資 ${N(a.m, 0)} 張（5 天 ${d("m")}）、融券 ${N(a.s, 0)} 張${ssr}、借券賣出 ${N(a.l, 0)} 張（5 天 ${d("l")}）。${wait}融資增加、股價不漲是散戶套牢；借券賣出一直加是法人在放空。`;
});
const revDates = computed(() => D.value.revenue.map((x) => x.ym));
const revLatest = computed(() => D.value.revenue.at(-1));
const ymShort = (s) => (s ? `${s.slice(2, 4)}/${+s.slice(5, 7)}` : "");
const streak = (v) => (!v ? "沒有連續" : v > 0 ? `連買 ${v} 天` : `連賣 ${-v} 天`);
const rsText = computed(() => {
  const v = M.value.rs;
  if (v == null) return "上市不到半年，還算不出來";
  return v >= 90 ? "近半年贏過九成股票" : v >= 70 ? "比七成股票強" : v >= 30 ? "跟大部分股票差不多" : "比七成股票弱";
});
// Beta 要搭配相關係數看：相關係數低（< 0.3），代表這檔漲跌和大盤關係不大，Beta 小不等於抗跌
const betaText = computed(() => {
  const b = M.value.beta, c = M.value.corr;
  if (b == null) return "資料不夠";
  const cc = c == null ? "" : `（和大盤的相關係數 ${N(c, 2)}）`;
  if (c != null && Math.abs(c) < 0.3) return `和大盤關係弱${cc}，漲跌主要看自己，Beta 小不代表抗跌`;
  return `大盤跌 10%，這檔平均約${b >= 0 ? "跌" : "漲"} ${N(Math.abs(b) * 10, 0)}%${cc}`;
});

const revCols = [
  { h: "月份", l: true, g: (r) => r.ym, f: (v) => v },
  { h: "營收（億）", g: (r) => r.rev, f: (v) => N(v, 2) },
  { h: "年增 %", g: (r) => r.yoy, f: (v) => S(v, 1), c: cls },
  { h: "月增 %", g: (r) => r.mom, f: (v) => S(v, 1), c: cls },
];
const peerCols = [
  { h: "股票", l: true, s: true, g: (r) => r.id, f: (v, r) => [[r.id, "muted"], [r.n, ""]], to: (r) => `/stock/${r.id}` },
  { h: "收盤", g: (r) => r.c, f: (v) => N(v, 2) },
  { h: "20 日 %", g: (r) => r.r20, f: (v) => S(v, 1), c: cls },
  { h: "成交值（億）", g: (r) => r.to, f: (v) => N(v, v >= 10 ? 0 : 1) },
  { h: "60 日 %", g: (r) => r.r60, f: (v) => S(v, 1), c: cls },
  { h: "RS", g: (r) => r.rs, f: (v) => N(v, 0) },
  { h: "距 52 週高", g: (r) => r.h52, f: (v) => (v == null ? "—" : `${N(v, 1)}%`) },
  { h: "營收年增 %", g: (r) => r.ry, f: (v) => S(v, 1), c: cls },
  { h: "外資 5 日", g: (r) => r.f5, f: (v) => S(v, 2), c: cls },
];

const watchRows = computed(() => (scr.value ? watch.ids.map((x) => scr.value.byId.get(x)).filter(Boolean) : []));
const watchCols = [
  { h: "", l: true, g: (r) => r.id, f: () => "★", c: () => "on", aria: (r) => `${r.n} 移出自選`,
    click: (r) => toggleWatch(r.id).catch((e) => message.error(`自選沒存成功：${e.message}`)) },
  ...peerCols.slice(0, 1),
  { h: "今天 %", g: (r) => r.r1, f: (v) => S(v, 2), c: cls },
  ...peerCols.slice(1),
];
</script>

<style scoped>
.mk .tiles { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
.find { display: flex; gap: 8px; margin: 4px 0 12px; }
.find .picker { flex: 1; min-width: 0; }
.head .whybtn { float: right; margin-top: 8px; }
.mine { display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: baseline; color: var(--text); }
.mine strong { font-size: var(--fs-h1); margin-left: auto; }
.head h1 { font-size: var(--fs-h1); margin: 4px 0; display: flex; align-items: center; gap: 6px; }
.head p { margin: 0 0 10px; }
.price { font-size: var(--fs-title); color: var(--text); margin: 0 4px; }
.ingroups { font-size: var(--fs-micro); font-weight: 400; color: var(--muted); }
.star { border: 0; background: none; font-size: var(--fs-h1); color: var(--muted); padding: 0 4px; cursor: pointer; }
.star.on { color: var(--warn); }
.tile small { font-size: var(--fs-small); font-weight: 400; margin-left: 2px; }
</style>
