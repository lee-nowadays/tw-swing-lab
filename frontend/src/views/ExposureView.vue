<template>
  <MeTabs />
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk" :class="{ 'show-why': explain.on }">
    <header class="head">
      <h1>部位分析</h1>
      <NButton text type="primary" class="whybtn" @click="explain.on = !explain.on">{{ explain.on ? "收起" : "看更多數字和說明" }}</NButton>
      <p class="muted">市值和賺賠用 {{ closeDates }} 收盤；連動、波動、產業用 {{ md(scr?.date) }} 的選股資料。台股和美股分開算。</p>
    </header>
    <StaleNote :date="scr?.date" what="選股資料" />

    <div v-if="!tw.length && !us.length" class="card muted">還沒有持倉。到<RouterLink to="/holdings">持倉</RouterLink>加入之後，這裡會算錢押在哪裡（曝險）和風險。</div>

    <template v-if="tw.length">
      <div class="tiles">
        <div class="tile"><div class="k">台股市值</div><div class="v">{{ N(total / 1e4, 0) }} 萬</div>
          <div class="d">{{ tw.length }} 檔・最大一檔占 {{ N(top1, 0) }}%</div></div>
        <div class="tile"><div class="k">未實現損益</div><div class="v" :class="cls(pnl)">{{ S(pnl / 1e4, 1) }} 萬</div>
          <div class="d"><span :class="cls(pnlPct)">{{ S(pnlPct, 1) }}%</span>（扣掉賣出費用的估計<template v-if="missing.length">；{{ missing.join("、") }} 缺價沒算</template>）</div></div>
        <div class="tile"><div class="k">押了多少大盤</div><div class="v">{{ N(expo.times, 2) }} 倍</div>
          <div class="d">大盤跌 10%，帳面大約少 {{ N(expo.exposure * 0.1 / 1e4, 1) }} 萬（槓桿 ETF 算 2 倍，和今天頁同一個算法）</div></div>
        <div class="tile more"><div class="k">一年大約上下晃多少（年化波動）</div><div class="v">{{ N(vol, 0) }}%</div>
          <div class="d">各檔 20 日波動照權重加起來，沒扣掉分散效果，偏高估</div></div>
        <div class="tile more"><div class="k">前三大占比（集中度）</div><div class="v">{{ N(top3, 0) }}%</div>
          <div class="d">{{ top3 >= 60 ? "很集中" : top3 >= 40 ? "偏集中" : "算分散" }}</div></div>
        <div class="tile more"><div class="k">站上 50 日線</div><div class="v">{{ N(above50, 0) }}%</div>
          <div class="d">照市值算，有多少部位還在上升趨勢</div></div>
      </div>

      <!-- ETF 成分透視（使用者 12/23：想知道實際押了多少台積電） -->
      <div v-if="through.split" class="card thru">
        <h3>拆開 ETF 之後，錢實際押在哪幾檔</h3>
        <p class="muted small">0050 照上市市值前 50 大估算，00631L 算兩倍的 0050；實際權重以發行商公布為準。<template v-if="lt?.date">市值用 {{ md(lt.date) }} 收盤。</template></p>
        <div v-for="x in through.items.slice(0, thruAll ? 30 : 8)" :key="x.id" class="bar thrubar">
          <RouterLink :to="`/stock/${x.id}`" class="lbl">{{ x.name || x.id }}</RouterLink>
          <span class="track"><i :style="{ width: `${Math.min(100, (x.value / through.items[0].value) * 100)}%` }" /></span>
          <span class="val num">{{ N(x.value / 1e4, x.value >= 1e5 ? 0 : 1) }} 萬</span>
          <span class="via muted">{{ x.via.join("、") }}・{{ N(x.share * 100, 0) }}%</span>
        </div>
        <NButton v-if="through.items.length > 8" text type="primary" @click="thruAll = !thruAll">{{ thruAll ? "只看前 8 檔" : `看前 ${Math.min(30, through.items.length)} 檔` }}</NButton>
        <p v-if="through.unknown.length" class="muted small">讀不到成分的 ETF：{{ through.unknown.map((u) => `${u.id}${u.name ? ` ${u.name}` : ""}（${N(u.value / 1e4, 0)} 萬）`).join("、") }}。主動式 ETF 的持股由發行商每天公布，網站還讀不到。</p>
        <p class="muted small">右邊的百分比是占台股市值的比例；00631L 是兩倍，所以加起來會超過 100%。</p>
      </div>
      <p v-else-if="ltLoaded && hasEtf && !lt?.etfs?.['0050']" class="card muted small">ETF 成分透視要等今晚收盤更新抓到上市公司股數後才有。</p>

      <div class="grid2">
        <div class="card">
          <h3>錢分在哪些產業（產業曝險）</h3>
          <p class="why">照市值算的權重。ETF 自己算一類。</p>
          <div v-for="g in sectors" :key="g.ind" class="bar">
            <span class="lbl">{{ g.ind }}</span>
            <span class="track"><i :style="{ width: `${g.w}%` }" /></span>
            <span class="val">{{ N(g.w, 0) }}%</span>
          </div>
        </div>
        <div class="card">
          <h3>要注意的</h3>
          <p class="why">從持倉的價量、法人和營收挑出來，只是提醒，不是賣出訊號。</p>
          <ul v-if="flags.length" class="list">
            <li v-for="f in flags" :key="f">{{ f }}</li>
          </ul>
          <p v-else class="muted">目前沒有特別的狀況。</p>
        </div>
      </div>

      <div class="card">
        <h3>每一檔</h3>
        <SortTable :cols="cols" :rows="tw" :sort="2" :row-key="(r) => r.id" />
      </div>
    </template>

    <div v-if="us.length" class="card">
      <h3>美股（美元）</h3>
      <SortTable :cols="usCols" :rows="us" :sort="1" :row-key="(r) => r.id" />
    </div>
      <Terms :keys="['Beta', '年化波動', '年化', '曝險', '集中度']" />
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, onMounted, ref } from "vue";
import { explain } from "../explain.js";
import { api } from "../api.js";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import SortTable from "../components/market/SortTable.vue";
import { N, S, cls } from "../components/market/fmt.js";
import { getScreener } from "../components/market/data.js";
import Terms from "../components/Terms.vue";
import StaleNote from "../components/StaleNote.vue";
import { amounts, lookThrough, marketExposure } from "../holdings.js";
import { loadSettings, settings } from "../settings.js";
const md = (s) => (s ? `${Number(String(s).slice(5, 7))}/${Number(String(s).slice(8, 10))}` : "—");

const loading = ref(true);
const error = ref("");
const holdings = ref([]);
const scr = ref(null);
async function load() {
  loading.value = true; error.value = "";
  try {
    [holdings.value, scr.value] = await Promise.all([api.get("/holdings"), getScreener()]);
    api.get("/etf-lookthrough").then((r) => { lt.value = r; }).catch(() => {}).finally(() => { ltLoaded.value = true; });
  }
  catch (e) { error.value = `讀不到資料：${e.message}`; }
  finally { loading.value = false; }
}
onMounted(() => { loadSettings(); load(); });

// 同一檔分好幾筆登記的，合成一列
function merge(list) {
  const m = new Map();
  for (const h of list) {
    const x = m.get(h.stock_id) || { id: h.stock_id, name: h.name, shares: 0, costSum: 0, costShares: 0, close: h.close };
    x.shares += h.shares;
    if (h.cost != null) { x.costSum += h.cost * h.shares; x.costShares += h.shares; }
    m.set(h.stock_id, x);
  }
  return [...m.values()];
}
const tw = computed(() => {
  const rows = merge(holdings.value.filter((h) => h.market !== "us"));
  const total = rows.reduce((s, x) => s + (x.close || 0) * x.shares, 0);
  return rows.map((x) => {
    const s = scr.value?.byId.get(x.id) || {};
    const value = (x.close || 0) * x.shares;
    const cost = x.costShares ? x.costSum / x.costShares : null;
    // 沒有收盤價的那檔不算賺賠（以前會算成整筆成本都賠掉）
    const a = x.close != null && cost != null ? amounts({ stock_id: x.id, shares: x.costShares, cost, close: x.close }, settings.fee_discount) : null;
    return { ...s, ...x, n: x.name || s.n, value, w: total ? (value / total) * 100 : 0, cost,
      pnl: a ? a.pnl : null, pnlPct: a ? a.ret * 100 : null };
  });
});
const us = computed(() => merge(holdings.value.filter((h) => h.market === "us")).map((x) => {
  const cost = x.costShares ? x.costSum / x.costShares : null;
  return { ...x, value: (x.close || 0) * x.shares, cost, pnlPct: cost && x.close != null ? (x.close / cost - 1) * 100 : null };
}));

const lt = ref(null);
const ltLoaded = ref(false);
const thruAll = ref(false);
const through = computed(() => lookThrough(tw.value.filter((x) => x.close != null), lt.value));
const hasEtf = computed(() => tw.value.some((x) => /^0/.test(String(x.id))));
const total = computed(() => tw.value.reduce((s, x) => s + x.value, 0));
const wsum = (k) => tw.value.reduce((s, x) => s + (x[k] ?? 0) * x.w, 0) / 100;
const vol = computed(() => wsum("vol"));
const pnl = computed(() => tw.value.reduce((s, x) => s + (x.pnl ?? 0), 0));
const missing = computed(() => holdings.value.filter((h) => h.market !== "us" && h.close == null).map((h) => h.stock_id));
const expo = computed(() => marketExposure(holdings.value));
const closeDates = computed(() => [...new Set(holdings.value.map((h) => h.close_date).filter(Boolean).map(String))].sort().map(md).join("、") || "最近一天");
const pnlPct = computed(() => {
  const c = tw.value.reduce((s, x) => s + (x.pnl != null ? x.cost * x.costShares : 0), 0);
  return c ? (pnl.value / c) * 100 : null;
});
const byW = computed(() => tw.value.map((x) => x.w).sort((a, b) => b - a));
const top1 = computed(() => byW.value[0] || 0);
const top3 = computed(() => byW.value.slice(0, 3).reduce((s, w) => s + w, 0));
const above50 = computed(() => tw.value.reduce((s, x) => s + (x.d50 > 0 ? x.w : 0), 0));
const sectors = computed(() => {
  const m = new Map();
  for (const x of tw.value) m.set(x.ind || "未分類", (m.get(x.ind || "未分類") || 0) + x.w);
  return [...m.entries()].map(([ind, w]) => ({ ind, w })).sort((a, b) => b.w - a.w);
});
const flags = computed(() => {
  const out = [];
  for (const x of tw.value) {
    const nm = `${x.id} ${x.n || ""}`.trim();
    if (x.w >= 30) out.push(`${nm} 占台股部位 ${N(x.w, 0)}%，一檔的漲跌就會左右整體。`);
    if (x.d50 != null && x.d50 < 0 && x.d200 != null && x.d200 < 0) out.push(`${nm} 跌破 50 日和 200 日線，趨勢轉弱。`);
    if (x.fs <= -5) out.push(`${nm} 外資連續賣超 ${-x.fs} 天。`);
    if (x.ts <= -3) out.push(`${nm} 投信連續賣超 ${-x.ts} 天。`);
    if (x.ry != null && x.ry < -10) out.push(`${nm} 最新月營收年減 ${N(-x.ry, 0)}%。`);
    if (x.h52 != null && x.h52 <= -30) out.push(`${nm} 離 52 週高點 ${N(x.h52, 0)}%。`);
  }
  const top = sectors.value[0];
  if (top && top.ind !== "ETF" && top.w >= 50) out.push(`${top.ind}占 ${N(top.w, 0)}%，產業集中。`);
  return out;
});

const cols = [
  { h: "股票", l: true, s: true, g: (r) => r.id, f: (v, r) => [[r.id, "muted"], [r.n || "", ""]], to: (r) => `/stock/${r.id}` },
  { h: "市值（萬）", g: (r) => r.value, f: (v) => N(v / 1e4, 1) },
  { h: "權重 %", g: (r) => r.w, f: (v) => N(v, 1) },
  { h: "損益 %", g: (r) => r.pnlPct, f: (v) => S(v, 1), c: cls },
  { h: "產業", l: true, s: true, g: (r) => r.ind, f: (v) => v || "—" },
  { h: "Beta", g: (r) => r.beta, f: (v) => N(v, 2) },
  { h: "波動 %", g: (r) => r.vol, f: (v) => N(v, 0) },
  { h: "20 日 %", g: (r) => r.r20, f: (v) => S(v, 1), c: cls },
  { h: "距 50 日線 %", g: (r) => r.d50, f: (v) => S(v, 1), c: cls },
  { h: "距 52 週高", g: (r) => r.h52, f: (v) => (v == null ? "—" : `${N(v, 1)}%`) },
  { h: "RS", g: (r) => r.rs, f: (v) => N(v, 0) },
  { h: "外資 5 日", g: (r) => r.f5, f: (v) => S(v, 2), c: cls },
  { h: "營收年增 %", g: (r) => r.ry, f: (v) => S(v, 1), c: cls },
];
const usCols = [
  { h: "代號", l: true, g: (r) => r.id, f: (v, r) => [[r.id, ""], [r.name || "", "muted"]] },
  { h: "市值（美元）", g: (r) => r.value, f: (v) => N(v, 0) },
  { h: "股數", g: (r) => r.shares, f: (v) => N(v, 0) },
  { h: "收盤", g: (r) => r.close, f: (v) => N(v, 2) },
  { h: "損益 %", g: (r) => r.pnlPct, f: (v) => S(v, 1), c: cls },
];
</script>

<style scoped>
.head h1 { font-size: var(--fs-h1); margin: 4px 0; }
.head p { margin: 0 0 10px; }
.bar { display: grid; grid-template-columns: 7.5em 1fr 3em; gap: 8px; align-items: center; font-size: var(--fs-small); margin: 6px 0; }
.lbl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.track { height: 10px; background: var(--card-2); border-radius: 5px; overflow: hidden; }
.track i { display: block; height: 100%; background: var(--accent); border-radius: 0 5px 5px 0; }
.val { text-align: right; font-variant-numeric: tabular-nums; }
.thru .thrubar { grid-template-columns: 6.5em 1fr 4.5em 9em; }
.thru .via { font-size: var(--fs-micro); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.thru .lbl { color: var(--text); }
@media (max-width: 600px) { .thru .thrubar { grid-template-columns: 5.5em 1fr 4em; } .thru .via { grid-column: 2 / -1; margin-top: -4px; } }
.small { font-size: var(--fs-small); }
</style>
