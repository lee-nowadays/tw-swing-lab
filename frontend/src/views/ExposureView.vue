<template>
  <MeTabs />
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk" :class="{ 'show-why': explain.on }">
    <header class="head">
      <h1 class="hide">持股分析</h1>
      <template v-if="here.length">
        <p v-if="closeText" class="muted">{{ closeText }}</p>
        <NButton v-if="full.on" text type="primary" class="whybtn" @click="explain.on = !explain.on">{{ explain.on ? "收起" : "看更多數字" }}</NButton>
      </template>
    </header>
    <StaleNote v-if="tw.length && !market.us" :date="scr?.date" what="選股資料" />

    <div v-if="!here.length" class="card">還沒有{{ market.us ? "美股" : "台股" }}持股。<RouterLink to="/holdings">登記 →</RouterLink></div>

    <UsExposure v-else-if="market.us" :list="here" :scr="usScr" :compact="phone && !explain.on" />

    <template v-else>
      <!-- 市值、賺賠在持倉，大盤跌 10% 在資產；數字格和每一檔的表只剩 Claude 看（full.js） -->
      <div v-if="full.on" class="tiles">
        <div class="tile"><div class="k">台股市值</div><div class="v">{{ total ? moneyIn(total) : "—" }}</div>
          <div class="d">{{ tw.length }} 檔<template v-if="total">・最大一檔占 {{ N(top1, 0) }}%</template></div></div>
        <div class="tile"><div class="k">賺賠</div><div class="v" :class="cls(pnl)">{{ signedMoney(pnl) }}</div>
          <div class="d"><template v-if="pnl != null"><span :class="cls(pnlPct)">{{ S(pnlPct, 1) }}%</span></template>{{ gapsText({ missing, noCost: tw.filter((h) => h.close != null && !(h.cost > 0)).map((h) => h.id) }) }}</div></div>
        <div class="tile"><div class="k">大盤跌 10%，大約少</div><div class="v">{{ total ? moneyIn(expo.exposure * 0.1) : "—" }}</div>
          <div class="d more"><template v-if="expo.times != null">跟著大盤動的錢是市值的 {{ N(expo.times, 2) }} 倍</template></div></div>
        <div class="tile more"><div class="k">一年大約上下晃多少（年化波動）</div><div class="v">{{ P(vol) }}</div>
          <div class="d">偏高估，沒扣掉分散效果{{ lacking(volW) }}</div></div>
        <div class="tile more"><div class="k">前三大占比（集中度）</div><div class="v">{{ total ? P(top3) : "—" }}</div>
          <div class="d">{{ !total ? "" : top3 >= 60 ? "很集中" : top3 >= 40 ? "偏集中" : "算分散" }}</div></div>
        <div class="tile more"><div class="k">站上 50 日線</div><div class="v">{{ P(above50) }}</div>
          <div class="d">{{ lacking(above50W) }}</div></div>
      </div>

      <div v-if="flags.length || (full.on && revWait)" class="card">
        <h3>要注意的</h3>
        <ul v-if="flags.length" class="list">
          <li v-for="f in flags" :key="f">{{ f }}</li>
        </ul>
        <p v-if="full.on && revWait" class="muted small">{{ revWait }}</p>
      </div>

      <div class="two">
      <!-- ETF 成分透視（使用者 12/23：想知道實際押了多少台積電） -->
      <div v-if="through.split" class="card thru">
        <h3>拆開 ETF，錢押在哪幾檔（占台股市值）</h3>
        <div v-for="x in through.items.slice(0, thruAll ? 30 : 8)" :key="x.id" class="bar thrubar">
          <RouterLink :to="`/stock/${x.id}`" class="lbl">{{ x.name || x.id }}</RouterLink>
          <span class="track"><i :style="{ width: `${Math.min(100, x.share * 100)}%` }" /></span>
          <span class="val num">{{ N(x.value, 0) }}・<b>{{ N(x.share * 100, 0) }}%</b></span>
          <span class="via muted">{{ x.via.join("、") }}</span>
        </div>
        <NButton v-if="through.items.length > 8" text type="primary" class="all" @click="thruAll = !thruAll">{{ thruAll ? "只看前 8 檔" : `看前 ${Math.min(30, through.items.length)} 檔` }}</NButton>
        <p v-if="through.unknown.length" class="warn small">讀不到成分的 ETF：{{ through.unknown.map((u) => `${u.id}${u.name ? ` ${u.name}` : ""}（${moneyIn(u.value)}）`).join("、") }}。</p>
        <details class="how small"><summary>怎麼算的</summary><p>0050 照上市市值前 50 大估算，00631L 算兩倍的 0050，所以加起來會超過 100%；實際權重以發行商公布為準。<template v-if="lt?.date">市值用 {{ md(lt.date) }} 收盤。</template></p></details>
      </div>
      <p v-else-if="ltFailed && hasEtf" class="card muted small">讀不到 ETF 裡面有哪些股票。<NButton size="small" @click="loadThrough">再試一次</NButton></p>

      <p v-if="lt && !full.on && !flags.length && !through.split && !ltFailed && hasEtf" class="card">讀不到 ETF 裡面有哪些股票。</p>

      <!-- 有 ETF 但讀不到成分時不畫：只會是一條「其他」 -->
      <div v-if="sectors.length && (through.split || !hasEtf)" class="card">
        <h3>錢分在哪些產業（占台股市值）</h3>
        <div v-for="g in sectors" :key="g.ind" class="bar">
          <span class="lbl">{{ g.ind }}</span>
          <span class="track"><i :style="{ width: `${Math.min(100, g.w)}%` }" /></span>
          <span class="val">{{ N(g.w, 0) }}%</span>
        </div>
      </div>
      </div>

      <div v-if="full.on" class="card">
        <h3>每一檔</h3>
        <SortTable :cols="cols" :rows="tw" :sort="2" :compact="phone && !explain.on" :row-key="(r) => r.id" />
      </div>
    </template>

    <Terms :keys="['Beta', '年化波動', '年化', '曝險', '集中度', 'RS']" v-if="full.on && tw.length && !market.us" />
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, onMounted, ref, watch } from "vue";
import { explain } from "../explain.js";
import { full } from "../full.js";
import { api } from "../api.js";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import SortTable from "../components/market/SortTable.vue";
import { N, S, cls } from "../components/market/fmt.js";
import { getScreener, getUsScreener } from "../components/market/data.js";
import UsExposure from "../components/UsExposure.vue";
import { market, only } from "../market.js";
import Terms from "../components/Terms.vue";
import StaleNote from "../components/StaleNote.vue";
import { amounts, gapsText, lookThrough, marketExposure, moneyIn, signedMoney } from "../holdings.js";
import { industries, weighted } from "../exposure.js";
import { priorTag, revenueWaiting } from "../freshness.js";
import { loadSettings, settings } from "../settings.js";
const md = (s) => (s ? `${Number(String(s).slice(5, 7))}/${Number(String(s).slice(8, 10))}` : "—");
const P = (x) => (x == null ? "—" : `${N(x, 0)}%`);

const loading = ref(true);
const error = ref("");
const holdings = ref([]);
const scr = ref(null), usScr = ref(null);
async function load() {
  loading.value = true; error.value = "";
  try {
    // 只有現在看的那一邊讀不到才算錯；美股的選股資料讀不到，市值、賺賠還是看得到
    const [h, t, u] = await Promise.allSettled([api.get("/holdings"), getScreener(), getUsScreener()]);
    if (h.status === "rejected") throw h.reason;
    holdings.value = h.value; scr.value = t.value || null; usScr.value = u.value || null;
    if (t.status === "rejected" && !market.us) throw t.reason;
    loadThrough();
  }
  catch (e) { error.value = `讀不到資料：${e.message}`; }
  finally { loading.value = false; }
}
// 還沒有資料（每天更新後才有）就不顯示那張卡；讀取失敗才說讀不到
function loadThrough() {
  ltFailed.value = false;
  api.get("/etf-lookthrough").then((r) => { lt.value = r; }).catch(() => { ltFailed.value = true; });
}
onMounted(() => { loadSettings(); load(); });
watch(() => market.cur, load); // 換另一邊時重讀：剛才那一邊讀不到的說明不能留著
const phone = ref(typeof window !== "undefined" && window.matchMedia?.("(max-width: 600px)").matches);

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
    const value = x.close != null ? x.close * x.shares : null; // 沒有收盤價：表格寫「—」，不是 0
    const cost = x.costShares ? x.costSum / x.costShares : null;
    // 沒有收盤價的那檔不算賺賠（以前會算成整筆成本都賠掉）
    const a = x.close != null && cost != null ? amounts({ stock_id: x.id, shares: x.costShares, cost, close: x.close }, settings.fee_discount) : null;
    return { ...s, ...x, n: x.name || s.n, value, w: value != null && total ? (value / total) * 100 : null, cost,
      pnl: a ? a.pnl : null, pnlPct: a ? a.ret * 100 : null };
  });
});
const here = computed(() => only(holdings.value, market.cur)); // 現在切到的那一邊

const lt = ref(null);
const ltFailed = ref(false);
// 展開了沒有記在這一筆瀏覽紀錄（跟 SortTable 的 remember 一樣）：點進個股再返回還是展開的
const thruAll = ref(!!history.state?.thru);
watch(thruAll, (v) => history.replaceState({ ...history.state, thru: v }, ""));
const through = computed(() => lookThrough(tw.value.filter((x) => x.close != null), lt.value));
const isEtf = (x) => /^00/.test(String(x.id));
const hasEtf = computed(() => tw.value.some(isEtf));
const total = computed(() => tw.value.reduce((s, x) => s + x.value, 0));
const volW = computed(() => weighted(tw.value, (x) => x.vol));
const vol = computed(() => volW.value.v);
const lacking = (x) => (x.missing.length ? `（${x.missing.join("、")} 資料不夠，沒算進去）` : "");
const revWait = computed(() => revenueWaiting(tw.value, scr.value?.rev_month, scr.value?.rev_coverage));
const pnl = computed(() => (tw.value.some((x) => x.pnl != null) ? tw.value.reduce((s, x) => s + (x.pnl ?? 0), 0) : null));
const missing = computed(() => holdings.value.filter((h) => h.market !== "us" && h.close == null).map((h) => h.stock_id));
const expo = computed(() => marketExposure(holdings.value));
// 台股、美股的收盤日分開寫；選股資料（波動、趨勢）的日期跟台股不一樣時才多寫一句
const closeText = computed(() => {
  const t = [...new Set(here.value.map((h) => h.close_date).filter(Boolean).map(String))].sort();
  if (!t.length) return "";
  const other = !market.us && scr.value?.date && String(scr.value.date) !== t.at(-1) ? `；波動、趨勢用 ${md(scr.value.date)} 的資料` : "";
  return `${t.map(md).join("、")} 收盤${other}`;
});
const pnlPct = computed(() => {
  const c = tw.value.reduce((s, x) => s + (x.pnl != null ? x.cost * x.costShares : 0), 0);
  return c ? (pnl.value / c) * 100 : null;
});
const byW = computed(() => tw.value.map((x) => x.w || 0).sort((a, b) => b - a));
const top1 = computed(() => byW.value[0] || 0);
const top3 = computed(() => byW.value.slice(0, 3).reduce((s, w) => s + w, 0));
const above50W = computed(() => weighted(tw.value, (x) => (x.d50 == null ? null : x.d50 > 0 ? 100 : 0)));
const above50 = computed(() => above50W.value.v);
const sectors = computed(() => industries(through.value, (id) => scr.value?.byId.get(id)?.ind));
// 「產業集中」只看自己買的個股：拿 0050 本來就有一大半是半導體，不用天天提醒
const own = computed(() => {
  const m = new Map();
  for (const x of tw.value) if (x.w && !isEtf(x)) m.set(x.ind || "未分類", (m.get(x.ind || "未分類") || 0) + x.w);
  return [...m.entries()].map(([ind, w]) => ({ ind, w })).sort((a, b) => b.w - a.w);
});
const flags = computed(() => {
  const out = [];
  for (const x of tw.value) {
    const nm = `${x.id} ${x.n || ""}`.trim();
    // ETF 本身就是一籃子股票，占得多不算押在一檔上
    if (x.w >= 30 && !isEtf(x)) out.push(`${nm} 占台股 ${N(x.w, 0)}%，一檔的漲跌就會左右整體。`);
    if (x.d50 != null && x.d50 < 0 && x.d200 != null && x.d200 < 0) out.push(`${nm} 跌破 50 日和 200 日線，趨勢轉弱。`);
    // ETF 的法人買賣超多半是造市、申購贖回，不是看壞
    if (!isEtf(x) && x.fs <= -5) out.push(`${nm} 外資連續賣超 ${-x.fs} 天。`);
    if (!isEtf(x) && x.ts <= -3) out.push(`${nm} 投信連續賣超 ${-x.ts} 天。`);
    if (x.ry != null && x.ry < -10) out.push(`${nm} ${x.rvm ? `${x.rvm % 100} 月` : "最新月"}營收年減 ${N(-x.ry, 0)}%。`);
    if (x.h52 != null && x.h52 <= -30) out.push(`${nm} 離一年高點 ${N(x.h52, 0)}%。`);
  }
  const top = own.value[0];
  if (top && top.w >= 50) out.push(`${top.ind}占 ${N(top.w, 0)}%，產業集中。`);
  return out;
});

const nameCell = (id, name) => (name ? [[name, "nm"], [id, "sid"]] : [[id, "nm"]]);
// more：手機先不畫，按「看更多數字」才出來
const allCols = [
  { h: "股票", l: true, s: true, td: "stack", g: (r) => r.id, f: (v, r) => nameCell(r.id, r.n), to: (r) => `/stock/${r.id}` },
  { h: "市值", g: (r) => r.value, f: (v) => N(v, 0) },
  { h: "占比 %", g: (r) => r.w, f: (v) => N(v, 1) },
  { h: "賺賠 %", g: (r) => r.pnlPct, f: (v) => S(v, 1), c: cls },
  { h: "產業", l: true, s: true, more: true, g: (r) => r.ind, f: (v) => v || "—" },
  { h: "Beta", more: true, g: (r) => r.beta, f: (v) => N(v, 2) },
  { h: "波動 %", more: true, g: (r) => r.vol, f: (v) => N(v, 0) },
  { h: "20 日\n漲跌 %", more: true, g: (r) => r.r20, f: (v) => S(v, 1), c: cls },
  { h: "離 50 日線 %", more: true, g: (r) => r.d50, f: (v) => S(v, 1), c: cls },
  { h: "離一年高點", more: true, g: (r) => r.h52, f: (v) => (v == null ? "—" : `${N(v, 1)}%`) },
  { h: "RS", more: true, g: (r) => r.rs, f: (v) => N(v, 0) },
  { h: "外資 5 日", more: true, g: (r) => r.f5, f: (v) => S(v, 2), c: cls },
  { h: "營收年增 %", more: true, g: (r) => r.ry, f: (v, r) => S(v, 1) + (v == null ? "" : priorTag(r)), c: cls },
];
// 整欄都沒有值的不列（例如 ETF 沒有營收）；前三欄一定留著，「照權重排」的位置才不會跑掉
const cols = computed(() => allCols.filter((c, i) => i < 3 || tw.value.some((r) => c.g(r) != null)));
</script>

<style scoped>
.head h1 { font-size: var(--fs-h1); margin: 4px 0; }
.head p { margin: 0 0 10px; }
.bar { display: grid; grid-template-columns: 7.5em 1fr 3em; gap: 8px; align-items: center; font-size: var(--fs-small); margin: 6px 0; }
.two { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0 12px; align-items: start; }
@media (min-width: 1200px) { .two:has(> .card + .card) { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); } }
.bar { max-width: 760px; } /* 電腦版不拉滿：名稱和數字離太遠會看錯列 */
.lbl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.track { height: 10px; background: var(--card-2); border-radius: 5px; overflow: hidden; }
.track i { display: block; height: 100%; background: var(--accent); border-radius: 0 5px 5px 0; }
.val { text-align: right; font-variant-numeric: tabular-nums; }
/* 一列都能點（連結的 ::after 蓋住整列），手機至少 44px 高 */
.thru .thrubar { position: relative; grid-template-columns: 6.5em 1fr 9.5em 12em; }
.thru .lbl::after { content: ""; position: absolute; inset: -3px 0; }
@media (pointer: coarse) { .thru .thrubar { min-height: 44px; margin: 2px 0; align-content: center; } .thru .lbl::after { inset: 0; } .thru .all { height: 44px; } .thru .how { margin-top: 10px; } }
.thru .via { font-size: var(--fs-micro); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.thru p { margin: 0 0 8px; }
.thru p:last-child { margin: 8px 0 0; }
.thru .lbl { color: var(--text); }
@media (max-width: 600px) { .thru .thrubar { grid-template-columns: 5.5em 1fr 9.5em; } .thru .via { grid-column: 2 / -1; margin-top: -4px; } }
.small { font-size: var(--fs-small); }
.mk :deep(td.stack > span) { display: block; }
.mk :deep(td.stack > .sep) { display: none; }
</style>
