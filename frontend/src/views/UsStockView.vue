<!-- 美股個股：和台股個股頁同一個樣子，先看這檔現在怎樣、跟我有什麼關係，其他數字收在「看更多」 -->
<template>
  <div class="mk stockpage" :class="{ 'show-why': more }">
    <form class="find" role="search" @submit.prevent="jump()">
      <StockPicker v-model="q" market="us" clear-after label="找美股" placeholder="代號或名稱，例如 NVDA、輝達、QQQ" @pick="jump($event)" />
      <NButton type="primary" attr-type="submit" aria-label="看這檔" class="gobtn"><Icon name="search" /></NButton>
    </form>

    <div v-if="!id" class="card">
      <h3>美股自選股</h3>
      <UsStale v-if="scr" :date="scr.date" :fresh="scr.fresh" />
      <WatchGroups />
      <template v-if="!watch.loaded" />
      <Loading v-else-if="!scr && !scrErr" />
      <p v-else-if="scrErr" class="error">{{ scrErr }} <NButton size="small" @click="loadSide">再試一次</NButton></p>
      <p v-else-if="!hereIds().length" class="muted">還沒有美股自選股。可以從<RouterLink to="/us/screen">美股選股</RouterLink>開始挑。</p>
      <template v-else><p class="muted small">{{ md(scr.date) }} 收盤</p><SortTable v-if="watchRows.length" :cols="watchCols" :rows="watchRows" :sort="3" sticky :row-key="(r) => r.id" /></template>
      <WatchMissing :by-id="scr?.byId" />
    </div>

    <template v-else>
      <Loading v-if="loading" />
      <div v-else-if="error" class="card error">{{ error }} <NButton v-if="!gone" size="small" @click="load">再試一次</NButton></div>
      <template v-else-if="D">
        <header class="head">
          <h1>{{ D.id }} {{ D.name }}
            <button class="star" :class="{ on: watched }" :aria-label="watched ? `移出「${watch.name}」` : `加入「${watch.name}」`" @click="toggle">{{ watched ? "★" : "☆" }}</button>
            <span v-if="inGroups.length" class="ingroups">在{{ inGroups.map((x) => `「${x}」`).join("") }}</span></h1>
          <p v-if="D.en" class="muted en">{{ D.en }}</p>
          <p class="quote"><b class="price num">US${{ N(last.c, 2) }}</b>
            <span class="num" :class="cls(r1)">{{ S(r1, 2) }}%</span>
            <span class="muted">{{ md(D.date) }} 收盤<template v-if="D.ind">・{{ D.ind }}</template></span></p>
        </header>
        <p v-if="D.held_back" class="stale-line">這檔最近價格跳了一大段，還在確認是不是股票分割，先停在 {{ md(D.date) }} 的收盤。</p>
        <UsStale v-else :date="D.date" :fresh="D.fresh" />

        <div class="summary">
          <RouterLink v-if="mine" to="/holdings" class="card mine">
            <span class="muted small">你持有</span>
            <div class="mline"><strong class="num">{{ moneyIn(mine.value, "US$") }}</strong>
              <span v-if="mine.pnl != null" class="pill num" :class="mine.pnl > 0 ? 'pos' : mine.pnl < 0 ? 'neg' : 'zero'">{{ signedMoney(mine.pnl, "US$") }}（{{ S(mine.ret * 100, 1) }}%）</span></div>
            <span class="muted small num">{{ sharesText(mine.shares) }}・均價 {{ mine.cost == null ? "還沒填" : `US$${N(mine.cost, 2)}` }}</span>
          </RouterLink>
          <div class="card state">
            <p class="sline"><strong>{{ trend.word }}</strong>・<span v-for="(x, i) in trend.bits" :key="x" class="bit">{{ x }}{{ i < trend.bits.length - 1 ? "・" : "" }}</span></p>
            <p v-if="leverText(D.lev)" class="muted small">{{ leverText(D.lev) }}</p>
            <p v-if="D.adr" class="muted small">{{ adrText(D.adr) }}。</p>
            <p v-if="nextText(D.soon?.next)" class="muted small">{{ nextText(D.soon.next) }}，美國日期。</p>
            <div v-if="M" class="rets" role="list" aria-label="報酬，含股息">
              <div v-for="r in rets" :key="r[0]" class="ret" role="listitem"><span class="muted">{{ r[0] }}</span><b class="num" :class="cls(r[1])">{{ r[1] == null ? "—" : `${S(r[1], 1)}%` }}</b></div>
            </div>
            <p v-else class="muted small">這檔不在每天計算的名單裡，或最近一次沒抓到，只有走勢圖。</p>
          </div>
        </div>

        <div class="card">
          <div class="chead"><h3>股價<span class="muted small">（美元，不含股息）</span></h3>
            <NButton size="small" secondary @click="lines = !lines"><Icon :name="lines ? 'chart' : 'plus'" /> {{ lines ? "只看 200 日線" : "20、50 日線和成交值" }}</NButton></div>
          <Legend :items="legend" />
          <LineBars :dates="dates" :height="chartH" :series="chart" :tfmt="(v) => N(v, 2)" />
          <LineBars v-if="lines" :dates="dates" :height="100" zero :series="[{ n: '成交值（億美元）', type: 'bar', c: 'var(--muted)', v: col('to') }]" :tfmt="(v) => N(v, 2)" />
        </div>

        <div v-if="D.fin" class="card">
          <div class="chead"><h3>季財報<span class="muted small">（{{ quarterText(D.fin.q.at(-1).end) }}）</span></h3></div>
          <p v-if="D.fin.old" class="stale-line">這一季已經有點久了，公司可能公布了更新的，Yahoo 還沒補上。</p>
          <p v-for="x in finText(D.fin)" :key="x" class="finline">{{ x }}</p>
          <p v-for="(x, i) in peText(D.pe)" :key="x" class="finline">{{ x }}<span v-if="i === 0 && D.pe.pe != null" class="muted small">　用 {{ md(D.date) }} 收盤算；最近一季到 {{ md(D.pe.end) }}，已經過了 {{ D.pe.days }} 天</span></p>
          <table class="fin">
            <thead><tr><th>季別</th><th>營收（億{{ ccyText(D.fin.ccy) }}）</th><th v-if="D.fin.ccy === 'USD'" class="r">每股盈餘</th></tr></thead>
            <tbody><tr v-for="x in [...D.fin.q].reverse()" :key="x.end">
              <td>{{ quarterText(x.end) }}</td>
              <td><div class="rev"><span class="bar"><i :style="{ width: `${finWidth(x.rev)}%` }" /></span><span class="num">{{ inYi(x.rev) }}</span></div></td>
              <td v-if="D.fin.ccy === 'USD'" class="r num">{{ N(x.eps, 2) }}</td></tr></tbody>
          </table>
          <p class="muted small finnote">Yahoo 整理的公司季報，有時比公司公布晚好幾週；缺的寫「—」。{{ D.fin.ccy === "USD" ? "每股盈餘是美元，含股票選擇權稀釋。" : `這家用${ccyText(D.fin.ccy)}記帳，每股盈餘換算不確定，先不列。` }}</p>
        </div>

        <details class="card morebox" @toggle="more = $event.target.open">
          <summary>看更多數字：{{ isEtf ? "波動、相對標普 500" : "波動、相對標普 500、同類股" }}</summary>
          <div v-if="M" class="tiles">
            <div class="tile"><div class="k">離 50 日線</div><div class="v" :class="cls(M.d50)">{{ pctOr(M.d50) }}</div><div class="d">200 日線 <span :class="cls(M.d200)">{{ pctOr(M.d200) }}</span>・20 日線 <span :class="cls(M.d20)">{{ pctOr(M.d20) }}</span></div></div>
            <div v-if="!isEtf" class="tile"><div class="k">相對強弱 RS</div><div class="v">{{ N(M.rs, 0) }}</div><div class="d">{{ usRsText(M.rs, D.adr_like) }}</div></div>
            <div class="tile"><div class="k">波動 / Beta</div><div class="v">{{ N(M.vol, 0) }}% / {{ N(M.beta, 2) }}</div><div class="d">{{ usBetaText(M.beta, M.corr) }}</div></div>
            <div v-if="D.soon?.short" class="tile"><div class="k">放空餘額</div><div class="v">{{ D.soon.short.pct == null ? "—" : `${N(D.soon.short.pct, 1)}%` }}</div><div class="d">{{ shortText(D.soon.short) }}</div></div>
            <div class="tile"><div class="k">日均成交值（20 日）</div><div class="v">{{ N(M.to, M.to >= 10 ? 0 : 1) }} 億美元</div><div v-if="M.vr != null" class="d">{{ md(D.date) }} 是平常的 {{ N(M.vr, 1) }} 倍</div></div>
          </div>
          <section v-if="D.id !== 'SPY' && hasRel" class="sec"><h3>相對標普 500</h3>
            <p class="why">股價除以 SPY（兩邊都不含股息），圖的第一天＝100。往上代表比大盤強。</p>
            <LineBars :dates="dates" :height="180" :refs="[100]" :series="[{ n: '相對標普 500', c: 'var(--c1)', v: col('rel') }]" /></section>
          <section v-if="D.peers.length > 1" class="sec"><h3>{{ isEtf ? "同一類 ETF" : "同類股" }}：{{ D.ind }}</h3>
            <p class="why">日均成交最大的 30 檔，這一檔標底色。<RouterLink :to="{ path: '/us/screen', query: { ind: D.ind } }">在選股表看全部</RouterLink></p>
            <SortTable :cols="peerCols" :rows="D.peers" :sort="3" :row-key="(r) => r.id" :row-class="(r) => (r.id === D.id ? 'me' : '')" :limit="peerLimit" /></section>
          <p class="muted small">美股個股頁還沒有法人和內部人買賣。漲跌顏色照台股習慣：紅漲綠跌。</p>
          <Terms :keys="['Beta', 'RS', '200 日線']" />
        </details>
      </template>
    </template>
  </div>
</template>

<script setup>
import { NButton, useMessage } from "naive-ui";
import { computed, onMounted, ref, watch as vwatch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../api.js";
import Icon from "../components/Icon.vue";
import Loading from "../components/Loading.vue";
import StockPicker from "../components/StockPicker.vue";
import Terms from "../components/Terms.vue";
import WatchGroups from "../components/WatchGroups.vue";
import Legend from "../components/market/Legend.js";
import LineBars from "../components/market/LineBars.vue";
import SortTable from "../components/market/SortTable.vue";
import UsStale from "../components/market/UsStale.vue";
import WatchMissing from "../components/market/WatchMissing.vue";
import { getUsScreener, groupsOf, hereIds, loadWatch, toggleWatch, watch } from "../components/market/data.js";
import { N, S, cls, md } from "../components/market/fmt.js";
import { moneyIn, ofStock, sharesText, signedMoney } from "../holdings.js";
import { codeLike, resolveStock } from "../stocks.js";
import { stockLink } from "../market.js";
import { adrText, ccyText, finText, inYi, leverText, nextText, peCell, peText, quarterText, shortText, usBetaText, usRsText, usTrend } from "../us.js";

const message = useMessage(), route = useRoute(), router = useRouter();
const id = computed(() => String(route.params.id || "").toUpperCase());
const pctOr = (x) => (x == null ? "—" : `${S(x, 1)}%`);
const more = ref(false), lines = ref(false);
const chartH = ref(typeof window !== "undefined" && window.innerWidth < 600 ? 200 : 260);

const q = ref("");
let jumps = 0;
async function jump(hit) {
  const text = hit ? "" : q.value.trim(), my = ++jumps;
  if (!hit && !text) return;
  let down = false;
  const s = hit || await resolveStock(text, "us").catch(() => { down = true; return null; });
  if (my !== jumps) return;
  const sid = s?.stock_id || codeLike(text);
  if (!sid) { message.warning(down ? "連不上網站，等一下再試" : `找不到「${text}」，從清單點一檔，或打代號`); return; }
  router.push(stockLink(sid));
  q.value = "";
}

const loading = ref(false), error = ref(""), gone = ref(false), D = ref(null);
async function load() {
  const sid = id.value;
  D.value = null; error.value = ""; loading.value = !!sid;
  if (!sid) return;
  let r = null, err = "";
  try { r = await api.get(`/us/stock/${encodeURIComponent(sid)}`); } catch (e) { gone.value = e.status === 404; err = e.status === 404 ? e.message : `讀不到 ${sid}：${e.message}`; }
  if (sid !== id.value) return; // 換下一檔之後才回來的不要
  D.value = r; error.value = err; loading.value = false;
}
const scr = ref(null), scrErr = ref(""), held = ref([]);
let heldOk = false;
function loadSide() {
  scrErr.value = "";
  if (!scr.value) getUsScreener().then((s) => (scr.value = s)).catch((e) => (scrErr.value = `讀不到美股選股表：${e.message}`));
  if (!heldOk) api.get("/holdings").then((r) => { held.value = r; heldOk = true; }).catch(() => {});
}
vwatch(id, () => { load(); loadSide(); });
onMounted(() => { load(); loadWatch().catch(() => {}); loadSide(); });

const watched = computed(() => watch.ids.includes(id.value)), inGroups = computed(() => groupsOf(id.value));
const toggle = () => toggleWatch(id.value).catch((e) => message.error(`自選沒存成功：${e.message}`));

const M = computed(() => D.value.metrics), isEtf = computed(() => D.value.etf);
const last = computed(() => D.value.bars.at(-1)), dates = computed(() => D.value.bars.map((b) => b.d));
const col = (k) => D.value.bars.map((b) => b[k]);
const hasRel = computed(() => D.value.bars.some((b) => b.rel != null));
// 最近一天漲跌：收盤價比前一天，和旁邊的價格對得起來（除息日不加回股息）
const r1 = computed(() => { const b = D.value.bars; return b.length > 1 ? (b.at(-1).c / b.at(-2).c - 1) * 100 : null; });
const gap = (k) => (last.value[k] ? (last.value.c / last.value[k] - 1) * 100 : null);
const trend = computed(() => usTrend({ d50: M.value?.d50 ?? gap("ma50"), d200: M.value?.d200 ?? gap("ma200"), h52: M.value?.h52 ?? null }));
const rets = computed(() => [["1 週", M.value.r5], ["1 個月", M.value.r20], ["半年", M.value.r120], ["一年", M.value.r250]]);
const mine = computed(() => {
  const rows = held.value.filter((h) => String(h.stock_id).toUpperCase() === id.value);
  return rows.length && D.value ? ofStock(rows, last.value.c) : null;
});
const finWidth = (v) => { const top = Math.max(...D.value.fin.q.map((x) => x.rev || 0)); return top > 0 && v > 0 ? Math.round((v / top) * 100) : 0; };
const legend = computed(() => (lines.value ? [["收盤", "var(--text)"], ["20 日線", "var(--c2)"], ["50 日線", "var(--c1)"], ["200 日線", "var(--c5)"]] : [["收盤", "var(--text)"], ["200 日線", "var(--c5)"]]));
const chart = computed(() => [{ n: "收盤", c: "var(--text)", v: col("c"), sw: 1.6 },
  ...(lines.value ? [{ n: "20 日線", c: "var(--c2)", v: col("ma20"), sw: 1.4 }, { n: "50 日線", c: "var(--c1)", v: col("ma50"), sw: 1.4 }] : []),
  { n: "200 日線", c: "var(--c5)", v: col("ma200"), sw: 1.6 }]);

const pc = (k, h, d = 1) => ({ h, g: (r) => r[k], f: (v) => S(v, d), c: cls });
const peerCols = [
  { h: "股票", l: true, s: true, g: (r) => r.id, f: (v, r) => [[r.n || r.id, "nm"], [r.id, "sid"]], to: (r) => `/us/stock/${r.id}`, td: "stack" },
  { h: "收盤 US$", g: (r) => r.c, f: (v) => N(v, 2) }, pc("r20", "20 日 %"), { h: "日均成交（億）", g: (r) => r.to, f: (v) => N(v, v >= 10 ? 0 : 1) }, pc("r60", "60 日 %"), pc("r250", "一年 %"),
  { h: "RS", g: (r) => r.rs, f: (v) => N(v, 0) }, { h: "距一年高點", g: (r) => r.h52, f: (v) => (v == null ? "—" : `${N(v, 1)}%`) }, pc("ry", "季營收年增 %"), { h: "本益比", g: (r) => r.pe, f: peCell },
];
const peerLimit = computed(() => { const me = D.value.peers.find((r) => r.id === D.value.id); return me ? Math.max(12, D.value.peers.filter((r) => (r.to ?? 0) >= (me.to ?? 0)).length) : 12; });
const watchRows = computed(() => (scr.value ? hereIds().map((x) => scr.value.byId.get(x)).filter(Boolean) : []));
const watchCols = [
  { h: "", l: true, g: (r) => r.id, f: () => "★", c: () => "on", aria: (r) => `${r.id} 移出自選`, click: (r) => toggleWatch(r.id).catch((e) => message.error(`自選沒存成功：${e.message}`)) },
  peerCols[0], peerCols[1], pc("r1", "1 日 %", 2), ...peerCols.slice(2),
];
</script>

<style scoped src="../components/market/stockpage.css"></style>
