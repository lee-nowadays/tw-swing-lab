<!-- 美股選股：標普 500、那斯達克 100 和常用 ETF。篩選只是整理數字，沒有一個是回測過的買進訊號，頁面上要寫清楚 -->
<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">美股選股資料載入失敗：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk show-why">
    <header class="head">
      <h1 class="hide">美股選股</h1>
      <p class="muted">{{ md(S0.date) }} 收盤</p>
    </header>
    <UsStale :date="S0.date" :fresh="S0.fresh" />
    <TabBar :value="preset" :tabs="shown.map((p) => [p.k, p.n, p.k === 'watch' && watch.loaded ? hereIds().length : null])" aria-label="篩選" @update:value="(k) => setQ({ p: k, v: undefined })" />
    <WatchGroups v-if="preset === 'watch'" />
    <p v-if="current.why" class="why">{{ current.why }}</p>

    <div class="filters">
      <NSelect v-model:value="picks" :options="stockOptions" :filter="match" multiple filterable clearable max-tag-count="responsive" placeholder="代號或名稱（可多選）" class="fq" aria-label="代號或名稱" />
      <NSelect v-model:value="inds" :options="indOptions" multiple filterable clearable max-tag-count="responsive" placeholder="所有類股（可多選）" class="fsel" aria-label="類股" />
      <template v-if="!current.any">
        <NCheckbox v-model:checked="ndOnly">只看那斯達克 100</NCheckbox>
        <NCheckbox v-if="!current.etf" v-model:checked="withEtf">含 ETF</NCheckbox>
      </template>
    </div>

    <div class="card">
      <nav class="colbar" aria-label="欄位">
        <NTabs :value="view" type="segment" size="small" class="vseg" @update:value="(v) => setQ({ v })"><NTab v-for="[k, n] in views" :key="k" :name="k">{{ n }}</NTab></NTabs>
        <span class="count muted">{{ N(rows.length, 0) }} 檔
        <NButton v-if="phone" text type="primary" class="allcols" @click="allCols = !allCols">{{ allCols ? "收起欄位" : "顯示全部欄位" }}</NButton></span></nav>
      <p v-if="preset === 'watch' && !watch.loaded" />
      <p v-else-if="!rows.length" class="muted">{{ preset === 'watch' && !hereIds().length ? "尚無自選股，點股票旁邊的 ☆ 就能加入" : "沒有符合條件的股票" }}</p>
      <SortTable v-else :key="`${preset}-${view}`" :cols="cols" :rows="rows" :sort="sortCol" :asc="!!current.asc && sortBy === current.sort" :limit="100" :remember="`us-${preset}-${view}`" sticky :compact="phone && !allCols" :row-key="(r) => r.id" />
      <WatchMissing v-if="preset === 'watch'" :by-id="S0.byId" />
    </div>
    <Terms :keys="['Beta', 'RS', '量比', '乖離率', '200 日線']" v-if="full.on">
      <p class="muted howto">有標普 500、那斯達克 100、台股 ADR 和常用 ETF，只照數據排序，不是買進建議。突破、拉回、跳空、強勢股這些美股個股策略都回測過，扣掉成本後都沒有穩定贏過長期持有 SPY。</p>
      <p class="muted howto">1 日漲跌幅用收盤價計算；5 日以上漲跌幅含配息。均線、52 週高點用收盤價。RS＝近半年漲跌幅（不含最近一週）在上面這些個股裡的百分位，99 最強，不含 ETF。日均成交金額是 20 日平均，單位億美元。Beta 和標普 500（SPY）比，用最近 120 個交易日。季營收年增率是最近一季和去年同季比，用 Yahoo 季報，可能比公司公布晚幾週；各公司季別不同，季底超過 140 天的不列。本益比＝收盤價 ÷ 近四季每股盈餘合計（公司公告數字，含一次性損益）；近四季合計虧損、資料缺季、財報太舊、剛分割的不計算，欄位裡會寫原因。下次財報是美國日期，寫「約」的是 Yahoo 預估，可能變動。放空餘額是 FINRA 每月兩次的結算資料，大約晚一週多。</p>
    </Terms>
    <Terms v-else :keys="['Beta', 'RS', '量比', '乖離率', '200 日線']" />
  </div>
</template>

<script setup>
import { NButton, NCheckbox, NSelect, NTab, NTabs, useMessage } from "naive-ui";
import { computed, onMounted, ref, watch as vwatch } from "vue";
import { useRoute, useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import Terms from "../components/Terms.vue";
import { full } from "../full.js";
import WatchGroups from "../components/WatchGroups.vue";
import SortTable from "../components/market/SortTable.vue";
import TabBar from "../components/market/TabBar.vue";
import UsStale from "../components/market/UsStale.vue";
import WatchMissing from "../components/market/WatchMissing.vue";
import { getUsScreener, hereIds, loadWatch, toggleWatch, watch } from "../components/market/data.js";
import { N, S, cls, md } from "../components/market/fmt.js";
import { bringFront } from "../components/market/sort.js";
import { peCell, quarterText } from "../us.js";

const message = useMessage(), route = useRoute(), router = useRouter();
const loading = ref(true), error = ref(""), S0 = ref(null);
async function load() {
  loading.value = true; error.value = "";
  try { S0.value = await getUsScreener(); } catch (e) { error.value = e.message; } finally { loading.value = false; }
  loadWatch().catch(() => {});
}
onMounted(load);

// full: true＝Claude 看的，平常不列（full.js）
const presets = [
  { k: "all", n: "全部", f: () => true, sort: "to" },
  { k: "watch", n: "★ 自選股", f: (r) => watch.ids.includes(r.id), sort: "r1", any: true },
  { k: "strong", n: "強勢股", why: "近半年漲幅前 10%（RS 90 以上），而且站上 50 日線、200 日線。", f: (r) => r.rs >= 90 && r.d50 > 0 && r.d200 > 0, sort: "rs" },
  { k: "high", n: "接近新高", why: "距 52 週高點（收盤價）3% 以內，而且站上 50 日線。", f: (r) => r.h52 != null && r.h52 >= -3 && r.d50 > 0, sort: "h52" },
  { k: "spike", n: "爆量", why: "最近一個交易日的成交金額是前 20 日平均的 2 倍以上，而且漲跌幅超過 3%。", f: (r) => r.vr >= 2 && Math.abs(r.r1) >= 3, sort: "vr" },
  { k: "back", full: true, n: "強勢拉回", why: "站上 200 日線、RS 70 以上，但跌破 20 日線。", f: (r) => r.rs >= 70 && r.d200 > 0 && r.d20 < 0, sort: "rs" },
  { k: "calm", full: true, n: "低波動", why: "年化波動率 20% 以下，而且站上 200 日線。", f: (r) => r.vol != null && r.vol <= 20 && r.d200 > 0, sort: "vol", asc: true },
  { k: "grow", n: "營收成長", why: "最近一季營收年增率 20% 以上。這個條件沒有回測過。", f: (r) => r.ry >= 20, sort: "ry", view: "fin" },
  { k: "pe", n: "本益比", why: "照近四季本益比由低到高排，這個排序沒有回測過。本益比低不一定便宜，可能是獲利快要衰退；有 * 的是單季獲利異常，本益比可能不準。", f: (r) => r.pe != null, sort: "pe", asc: true, view: "fin" },
  { k: "weak", n: "跌深", why: "近 20 日跌幅超過 15%。", f: (r) => r.r20 <= -15, sort: "r20", asc: true },
  { k: "etf", n: "ETF", why: "大盤、類股、債券、商品、槓桿等常用 ETF。", f: (r) => r.etf, sort: "to", etf: true },
];
const shown = presets.filter((p) => full.on || !p.full);
const preset = computed(() => (shown.some((p) => p.k === route.query.p) ? route.query.p : "all"));
const current = computed(() => shown.find((p) => p.k === preset.value));
function setQ(x) {
  history.replaceState({ ...history.state, table: null }, "");
  router.replace({ query: { ...route.query, ...x } });
}

// 篩選記在這一筆瀏覽紀錄：點進個股再返回，還是剛才那張表（和台股選股頁一樣）
const kept = history.state?.usFilters;
const picks = ref(kept?.picks || []);
const inds = ref(kept?.inds || (route.query.ind ? [String(route.query.ind)] : []));
const ndOnly = ref(kept?.ndOnly ?? false), withEtf = ref(kept?.withEtf ?? false);
vwatch(preset, () => { picks.value = []; });
vwatch([picks, inds, ndOnly, withEtf, () => route.fullPath], () => {
  if (route.path !== "/us/screen") return;
  history.replaceState({ ...history.state, usFilters: { picks: [...picks.value], inds: [...inds.value], ndOnly: ndOnly.value, withEtf: withEtf.value } }, "");
});

const indOptions = computed(() => [...new Set(S0.value.rows.map((r) => r.ind))].sort((a, b) => a.localeCompare(b, "zh-TW")).map((g) => ({ label: g, value: g })));
const stockOptions = computed(() => S0.value.rows.map((r) => ({ label: `${r.id} ${r.n || ""}`, value: r.id, en: r.en })));
const match = (q, o) => `${o.label} ${o.en || ""}`.toLowerCase().includes(q.trim().toLowerCase()); // 中文名、英文名都找得到
const rows = computed(() => {
  const p = current.value;
  if (picks.value.length) return S0.value.rows.filter((r) => picks.value.includes(r.id));
  const wantsEtf = p.any || p.etf || withEtf.value || inds.value.some((x) => x.startsWith("ETF"));
  return S0.value.rows.filter((r) => p.f(r) && (wantsEtf || !r.etf) && (p.any || !ndOnly.value || r.nd || (p.etf && r.etf)) && (!inds.value.length || inds.value.includes(r.ind)));
});

const pc = (k, h, d = 1) => ({ h, g: (r) => r[k], f: (v) => S(v, d), c: cls, k });
const allColumns = [
  { h: "", l: true, g: (r) => r.id, f: (v) => (watch.ids.includes(v) ? "★" : "☆"), c: (v) => (watch.ids.includes(v) ? "on" : ""), aria: (r) => `${r.id} 加入或移出自選股`,
    click: (r) => toggleWatch(r.id).catch((e) => message.error(`自選股儲存失敗：${e.message}`)) },
  { h: "股票", l: true, s: true, g: (r) => r.id, f: (v, r) => [[r.n || r.id, "nm"], [r.id, "sid"]], to: (r) => `/us/stock/${r.id}`, td: "stack" },
  { h: "類股", l: true, s: true, g: (r) => r.ind, f: (v) => v, more: true },
  { h: "收盤\nUS$", g: (r) => r.c, f: (v) => N(v, 2), k: "c" }, pc("r1", "1日\n漲跌%", 2), { ...pc("r5", "5日\n漲跌%"), more: true }, pc("r20", "20日\n漲跌%"),
  { ...pc("r60", "60日\n漲跌%"), more: true }, { ...pc("r250", "近1年\n漲跌%"), more: true }, { h: "距52週\n高點", g: (r) => r.h52, f: (v) => (v == null ? "—" : `${N(v, 1)}%`), k: "h52" },
  { h: "RS", g: (r) => r.rs, f: (v) => N(v, 0), k: "rs" }, { ...pc("d50", "50日線\n乖離率%"), more: true }, { ...pc("d200", "200日線\n乖離率%"), more: true },
  { h: "日均成交\n億美元", g: (r) => r.to, f: (v) => N(v, v >= 10 ? 0 : 1), k: "to" }, { h: "量比", g: (r) => r.vr, f: (v) => (v == null ? "—" : N(v, 1)), k: "vr", more: true },
  { h: "年化\n波動率%", g: (r) => r.vol, f: (v) => N(v, 0), k: "vol", more: true }, { h: "Beta", g: (r) => r.beta, f: (v) => N(v, 2), more: true },
  { h: "本益比", g: (r) => r.pe, f: peCell, k: "pe", fin: true }, { ...pc("ry", "季營收\n年增率%"), fin: true }, { h: "單季EPS\nUS$", g: (r) => r.eps, f: (v) => N(v, 2), more: true, fin: true }, { h: "財報季別", g: (r) => r.qe, f: (v) => quarterText(v) || "—", more: true, fin: true },
  { h: "下次財報", g: (r) => (r.nd_day ? Date.parse(r.nd_day) : null), f: (v, r) => (r.nd_day ? `${r.nd_est ? "約 " : ""}${md(r.nd_day)}` : "—"), fin: true },
  { h: "放空占\n流通股%", g: (r) => r.sp, f: (v) => N(v, 1), fin: true },
];
// 欄位分兩組看，和台股選股頁一樣；營收成長、本益比這兩個篩選先看財報那組
const views = [["px", "價量"], ["fin", "財報、放空"]];
const view = computed(() => (views.some(([k]) => k === route.query.v) ? route.query.v : current.value.view || "px"));
const sortBy = computed(() => (!!allColumns.find((c) => c.k === current.value.sort)?.fin === (view.value === "fin") ? current.value.sort : view.value === "fin" ? "ry" : "to"));
const phone = ref(typeof window !== "undefined" && window.matchMedia?.("(max-width: 600px)").matches);
const cols = computed(() => {
  const list = allColumns.filter((c) => c.k === "c" || !c.k && c.l || (view.value === "fin") === !!c.fin);
  return phone.value ? bringFront(list, [sortBy.value]) : list;
});
const sortCol = computed(() => cols.value.findIndex((c) => c.k === sortBy.value));
const allCols = ref(false);
</script>

<style scoped>
.filters { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; margin: 0 0 12px; font-size: var(--fs-small); }
.filters .fq { width: 280px; }
.filters .fsel { width: 240px; }
@media (max-width: 600px) {
  .filters { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .filters .fq, .filters .fsel { width: auto; min-width: 0; grid-column: 1 / -1; }
}
.mk > .why { margin-top: 8px; }
.colbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 8px; }
.allcols { margin-left: 8px; font-size: var(--fs-small); }
.filters :deep(.n-checkbox) { position: relative; }
.filters :deep(.n-checkbox)::after { content: ""; position: absolute; inset: -10px 0; }
.allcols { z-index: 4; } /* 下面的欄位名稱那排（SortTable .colhead）不要蓋掉放大的範圍 */
.allcols::after { inset: -15px 0 -16px; }
.howto { line-height: 1.6; font-size: var(--fs-small); margin: 12px 0 0; }
</style>
