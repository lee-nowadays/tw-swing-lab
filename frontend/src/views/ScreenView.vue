<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">選股資料載入失敗：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk show-why">
    <header class="head">
      <h1 class="hide">選股</h1>
      <p class="muted">{{ md(S0.date) }} 收盤{{ S0.rev_coverage?.prior_month ? `，${ym(S0.rev_month)}營收公布中` : "" }}</p>
    </header>
    <StaleNote :date="S0.date" what="選股資料" />

    <TabBar :value="preset" :tabs="shown.map((p) => [p.k, p.n, p.k === 'watch' && watch.loaded ? hereIds().length : null])" aria-label="篩選" @update:value="(k) => setQ({ p: k })" />
    <WatchGroups v-if="preset === 'watch'" />
    <p v-if="current.why" class="why">{{ current.why }}</p>
    <p v-if="caveat" class="why warn">{{ caveat }}</p>

    <div class="filters">
      <!-- 代號或名稱、產業都可以多選（使用者 12/22） -->
      <NSelect v-model:value="picks" :options="stockOptions" multiple filterable clearable max-tag-count="responsive" placeholder="代號或名稱（可多選）"
        class="fq" aria-label="代號或名稱" />
      <NSelect v-model:value="inds" :options="indOptions" multiple filterable clearable max-tag-count="responsive" placeholder="所有類股（可多選）"
        class="fsel" aria-label="類股" />
      <template v-if="!current.any">
        <NCheckbox v-model:checked="liquidOnly">日均成交金額 <span class="keep">5,000 萬以上</span></NCheckbox>
        <NCheckbox v-model:checked="withEtf"><span class="keep">含 ETF</span></NCheckbox>
      </template>
    </div>

    <div class="card">
      <nav class="colbar" aria-label="欄位">
        <NTabs :value="view" type="segment" size="small" class="vseg" @update:value="(v) => setQ({ v })">
          <NTab v-for="v in views" :key="v[0]" :name="v[0]">{{ v[1] }}</NTab>
        </NTabs>
        <span class="count muted">{{ N(rows.length, 0) }} 檔
          <NButton v-if="phone" text type="primary" class="allcols" @click="allCols = !allCols">{{ allCols ? "收起欄位" : "顯示全部欄位" }}</NButton></span>
      </nav>
      <p v-if="preset === 'watch' && !watch.loaded" />
      <p v-else-if="!rows.length" class="muted">{{ preset === 'watch' && !hereIds().length ? "尚無自選股，點股票旁邊的 ☆ 就能加入" : "沒有符合條件的股票" }}</p>
      <SortTable v-else :key="preset + view" :cols="cols" :rows="rows" :sort="sortCol" :asc="!!current.asc && cols[sortCol]?.k === current.sort" :limit="100" :remember="preset + view" sticky :compact="phone && !allCols"
        :row-key="(r) => r.id" />
      <p v-if="view === 'flow' && instLag(fresh, S0.date)" class="muted small">{{ instLag(fresh, S0.date) }}</p>
      <p v-if="view === 'cr' && S0.credit_date" class="muted small">融資融券資料日期：{{ S0.credit_date }}</p>
      <WatchMissing v-if="preset === 'watch'" :by-id="S0.byId" />
    </div>
    <Terms :keys="['Beta', 'RS', '量比', '乖離率', '融資', '融券', '借券', '軋空']" v-if="full.on">
      <p class="muted howto">RS＝近半年漲跌幅（不含最近一週）在日均成交金額達標的股票裡的百分位，99 最強。距52週高點、均線用還原股價計算；距52週高點只算上市滿 250 個交易日的股票，和市場總覽的新高家數算法一樣。
      Beta 低、和大盤的相關係數也低（0.3 以下），代表和大盤關聯性低，不代表抗跌。類股用證交所、櫃買中心公司基本資料的產業別。
      法人買賣超是金額（億元，股數×收盤價）。營收年增率用交易所公布的去年同月營收；去年同月不到 5,000 萬的不算（基期太低）。
      資券欄是融資融券和借券賣出餘額（證交所晚上公布）；券資比＝融券 ÷ 融資；空單回補天數＝（融券＋借券賣出）÷ 20 日均量。</p>
    </Terms>
    <Terms v-else :keys="['Beta', 'RS', '量比', '乖離率']" />
  </div>
</template>

<script setup>
import { NButton, NCheckbox, NSelect, NTab, NTabs, useMessage } from "naive-ui";
const message = useMessage();
import { computed, onMounted, ref, watch as vwatch } from "vue";
import { useRoute, useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import StaleNote from "../components/StaleNote.vue";
import WatchGroups from "../components/WatchGroups.vue";
import SortTable from "../components/market/SortTable.vue";
import TabBar from "../components/market/TabBar.vue";
import WatchMissing from "../components/market/WatchMissing.vue";
import { N, S, cls, md, streakText } from "../components/market/fmt.js";
import { bringFront } from "../components/market/sort.js";
import { getScreener, hereIds, loadWatch, toggleWatch, watch, ym } from "../components/market/data.js";
import { accumText, getFreshness, instLag, priorTag, revenueCaveat } from "../freshness.js";
import Terms from "../components/Terms.vue";
import { full } from "../full.js";

const route = useRoute();
const router = useRouter();
const loading = ref(true);
const error = ref("");
const S0 = ref(null);
const fresh = ref(null);
async function load() {
  loading.value = true; error.value = "";
  try { S0.value = await getScreener(); } catch (e) { error.value = e.message; } finally { loading.value = false; }
  loadWatch().catch(() => {});
}
onMounted(() => { load(); getFreshness().then((f) => (fresh.value = f)).catch(() => {}); });

// full: true＝Claude 看的（融資、借券），平常不列（full.js）
const presets = [
  { k: "all", n: "全部", f: () => true, sort: "to" },
  { k: "watch", n: "★ 自選股", f: (r) => watch.ids.includes(r.id), sort: "r1", etf: true, any: true },
  { k: "strong", n: "強勢股", why: "近半年漲幅前 10%（RS 90 以上），而且站上 50 日線、200 日線。", f: (r) => r.rs >= 90 && r.d50 > 0 && r.d200 > 0, sort: "rs" },
  { k: "high", n: "接近新高", why: "距 52 週高點 3% 以內，而且站上 50 日線。", f: (r) => r.h52 != null && r.h52 >= -3 && r.d50 > 0, sort: "h52" },
  { k: "revhigh", n: "營收創新高", why: "最新月營收創近 12 個月新高，而且年增率是正的。", f: (r) => r.rh && r.ry > 0 && !r.rvm, sort: "ry", view: "rev", rev: true },
  { k: "trust", n: "投信連買", why: "投信連續買超 3 天以上，照近 5 日買超金額排序。", f: (r) => r.ts >= 3, sort: "t5", also: ["ts"], view: "flow" },
  { k: "foreign", n: "外資買超", why: "外資近 5 日買超 2 億以上。", f: (r) => r.f5 >= 2, sort: "f5", view: "flow" },
  { k: "sbl", full: true, n: "借券大增", why: "借券賣出餘額 5 日增加 1 億元以上。", f: (r) => r.lv5 >= 1, sort: "lv5", view: "cr", need: 6 },
  { k: "cover", full: true, n: "借券回補", why: "借券賣出餘額 5 日減少 1 億元以上。", f: (r) => r.lv5 <= -1, sort: "lv5", asc: true, view: "cr", need: 6 },
  { k: "squeeze", full: true, n: "軋空候選", why: "券資比 30% 以上，而且站上 50 日線。", f: (r) => r.ssr >= 30 && r.d50 > 0, sort: "ssr", view: "cr" },
  { k: "mout", full: true, n: "融資減少", why: "融資餘額 5 日減少 10% 以上，而且近 5 日股價沒有下跌。", f: (r) => r.mp5 <= -10 && r.r5 >= 0, sort: "mp5", asc: true, view: "cr", need: 6 },
  { k: "spike", n: "爆量", why: "最近一個交易日的成交金額是前 20 日平均的 2 倍以上，而且漲跌幅超過 3%。", f: (r) => r.vr >= 2 && Math.abs(r.r1) >= 3, sort: "vr" },
  { k: "weak", n: "跌深", why: "近 20 日跌幅超過 20%。", f: (r) => r.r20 <= -20, sort: "r20", asc: true },
];
const shown = presets.filter((p) => full.on || !p.full);
const preset = computed(() => (shown.some((p) => p.k === route.query.p) ? route.query.p : "all"));
const current = computed(() => shown.find((p) => p.k === preset.value));
// 資料還不夠或還沒收齊的篩選，先說一聲，免得以為「沒有股票符合」
const caveat = computed(() => {
  const p = current.value, s = S0.value;
  if (p.need && s.credit_run != null && s.credit_run < p.need) {
    return `融資融券資料已累積 ${s.credit_run} 天，5 日增減${accumText(s.credit_run, p.need)}，這個篩選還沒有結果。`;
  }
  return p.rev || view.value === "rev" ? revenueCaveat(s.rev_coverage, s.rev_month, !!p.rev) : "";
});
const views = [["px", "價量"], ["flow", "法人買賣"], ...(full.on ? [["cr", "資券"]] : []), ["rev", "營收"]];
const view = computed(() => (views.some((v) => v[0] === route.query.v) ? route.query.v : current.value.view || "px"));
function setQ(x) {
  const next = { ...route.query, ...x };
  if (x.p) delete next.v; // 換篩選時改用那個篩選預設的欄位
  history.replaceState({ ...history.state, table: null }, ""); // 換表就從頭看，不沿用上一張展開幾列
  router.replace({ query: next });
}

// 篩選也記在這一筆瀏覽紀錄（和 SortTable 的 remember 一樣）：點進個股再按返回，才會是剛才那張表
const kept = history.state?.filters;
const picks = ref(kept?.picks || []);
const inds = ref(kept?.inds || (route.query.ind ? [String(route.query.ind)] : []));
const liquidOnly = ref(kept?.liquidOnly ?? true);
// 從 ETF 個股頁點「看其他 ETF」過來時要含 ETF，不然整張表是空的
const withEtf = ref(kept?.withEtf ?? !!route.query.etf);
// 指定的股票只在那個篩選有效：帶到別的篩選，會被當成符合那邊的條件
vwatch(preset, () => { picks.value = []; });
// 再點一次「選股」是新的一筆紀錄，畫面上的篩選還在，所以換網址也要記；離開這一頁時不記（那時已經是別頁的紀錄）
vwatch([picks, inds, liquidOnly, withEtf, () => route.fullPath], () => {
  if (route.path !== "/screen") return;
  history.replaceState({ ...history.state, filters: { picks: [...picks.value], inds: [...inds.value], liquidOnly: liquidOnly.value, withEtf: withEtf.value } }, "");
});

const indOptions = computed(() => industries.value.map((g) => ({ label: g, value: g })));
const industries = computed(() => [...new Set(S0.value.rows.filter((r) => withEtf.value || !r.etf).map((r) => r.ind))].sort((a, b) => a.localeCompare(b, "zh-TW")));
const stockOptions = computed(() => S0.value.rows.map((r) => ({ label: `${r.id} ${r.n || ""}`, value: r.id })));
const rows = computed(() => {
  const p = current.value;
  // 指定了股票就只看那幾檔（不管上面的條件，不然選了 ETF 或成交小的會看不到）
  if (picks.value.length) return S0.value.rows.filter((r) => picks.value.includes(r.id));
  return S0.value.rows.filter((r) =>
    p.f(r) && (p.any || withEtf.value || !r.etf) && (p.any || !liquidOnly.value || r.to >= 0.5)
    && (!inds.value.length || inds.value.includes(r.ind)));
});

const pc = (k, h, d = 1) => ({ h, g: (r) => r[k], f: (v) => S(v, d), c: cls, k });
const star = { h: "", l: true, g: (r) => r.id, f: (v) => (watch.ids.includes(v) ? "★" : "☆"),
  c: (v) => (watch.ids.includes(v) ? "on" : ""), aria: (r) => `${r.n} 加入或移出自選股`,
  click: (r) => toggleWatch(r.id).catch((e) => message.error(`自選股儲存失敗：${e.message}`)) };
// 名稱在上（粗）、代號在下（小字），一列兩行（設計審查 9）
const name = { h: "股票", l: true, s: true, g: (r) => r.id, f: (v, r) => [[r.n || r.id, "nm"], [r.id, "sid"]], to: (r) => `/stock/${r.id}`, td: "stack" };
const indCol = { h: "類股", l: true, s: true, g: (r) => r.ind, f: (v) => v };
const colsBy = {
  px: [
    { h: "收盤", g: (r) => r.c, f: (v) => N(v, 2), k: "c" }, pc("r1", "1日\n漲跌%", 2), { ...pc("r5", "5日\n漲跌%"), more: true }, pc("r20", "20日\n漲跌%"),
    { ...pc("r60", "60日\n漲跌%"), more: true }, { h: "距52週\n高點", g: (r) => r.h52, f: (v) => (v == null ? "—" : `${N(v, 1)}%`), k: "h52" },
    { h: "RS", g: (r) => r.rs, f: (v) => N(v, 0), k: "rs" },
    { ...pc("d50", "50日線\n乖離率%"), more: true }, { ...pc("d200", "200日線\n乖離率%"), more: true },
    { h: "日均成交\n（億）", g: (r) => r.to, f: (v) => N(v, v >= 10 ? 0 : 1), k: "to" },
    { h: "量比", g: (r) => r.vr, f: (v) => (v == null ? "—" : N(v, 1)), k: "vr", more: true },
    { h: "年化\n波動率%", g: (r) => r.vol, f: (v) => N(v, 0), more: true }, { h: "Beta", g: (r) => r.beta, f: (v) => N(v, 2), more: true },
    { h: "大盤\n相關係數", g: (r) => r.corr, f: (v) => N(v, 2), more: true },
  ],
  flow: [
    pc("f5", "外資5日\n（億）", 2), { ...pc("f20", "外資20日\n（億）", 2), more: true }, { h: "外資\n連買連賣", g: (r) => r.fs, f: (v) => streak(v), c: cls },
    pc("t5", "投信5日\n（億）", 2), { ...pc("t20", "投信20日\n（億）", 2), more: true }, { h: "投信\n連買連賣", g: (r) => r.ts, f: (v) => streak(v), c: cls, k: "ts" },
    { ...pc("r5", "5日\n漲跌%"), more: true }, pc("r20", "20日\n漲跌%"), { h: "日均成交\n（億）", g: (r) => r.to, f: (v) => N(v, v >= 10 ? 0 : 1), more: true },
  ],
  cr: [
    { h: "融資餘額\n（張）", g: (r) => r.mb, f: (v) => N(v, 0), k: "mb" }, { ...pc("md5", "融資5日\n增減(張)", 0), more: true }, pc("mp5", "融資5日\n增減%"),
    { h: "融資\n使用率%", g: (r) => r.mu, f: (v) => N(v, 1), k: "mu" },
    { h: "券資比%", g: (r) => r.ssr, f: (v) => N(v, 1), k: "ssr" },
    { h: "借券賣出\n餘額(張)", g: (r) => r.lb, f: (v) => N(v, 0), k: "lb" }, { ...pc("ld5", "借券5日\n增減(張)", 0), more: true }, { ...pc("ld20", "借券20日\n增減(張)", 0), more: true },
    { ...pc("lv5", "借券5日\n增減(億)", 2), more: true },
    { h: "空單\n回補天數", g: (r) => r.lcov, f: (v) => N(v, 1), k: "lcov" },
    pc("r5", "5日\n漲跌%"), pc("r20", "20日\n漲跌%"),
  ],
  rev: [
    { h: "月營收\n（億）", g: (r) => r.rv, f: (v, r) => N(v, 1) + priorTag(r) }, { ...pc("ry", "年增率%"), f: (v, r) => S(v, 1) + (v == null ? "" : priorTag(r)) }, { ...pc("rm", "月增率%"), more: true }, pc("ry3", "近3月\n年增率%"),
    { h: "營收\n創新高", g: (r) => r.rh, f: (v, r) => (v == null ? "—" : v ? `是${priorTag(r)}` : "") },
    pc("r20", "20日\n漲跌%"), { ...pc("r60", "60日\n漲跌%"), more: true }, { h: "RS", g: (r) => r.rs, f: (v) => N(v, 0), more: true },
  ],
};
// 手機：先只看重要的幾欄（標 more 的收起來），可以展開；前兩欄固定（使用者 12/22：選股 UIUX）
const phone = ref(typeof window !== "undefined" && window.matchMedia?.("(max-width: 600px)").matches);
const allCols = ref(false);
const streak = (v) => (!v ? "—" : streakText(v));
const cols = computed(() => {
  const list = [star, name, { ...indCol, more: true }, ...colsBy[view.value]], sort = [current.value.sort, "to"].find((k) => list.some((c) => c.k === k));
  return phone.value && sort ? bringFront(list, [sort, ...(current.value.also || [])]) : list;
});
const sortCol = computed(() => {
  const at = (k) => cols.value.findIndex((c) => c.k === k);
  return [at(current.value.sort), at("to"), 3].find((i) => i >= 0);
});
</script>

<style scoped>
.filters { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; margin: 0 0 12px; font-size: var(--fs-small); }
.filters .fq { width: 280px; }
.filters .fsel { width: 240px; }
/* 手機：搜尋和產業各半、勾選框自己一行（設計審查 r12-8） */
@media (max-width: 600px) {
  .filters { display: grid; grid-template-columns: auto 1fr; gap: 8px; }
  .filters .fq, .filters .fsel { width: auto; min-width: 0; grid-column: 1 / -1; }
  .filters :deep(.n-checkbox) { grid-column: span 1; }
}
.mk > .why { margin-top: 8px; }
.colbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 8px; }
/* 勾選框、「看全部欄位」的字不大，手指按得到的範圍放大到 44px，版面不變 */
.filters :deep(.n-checkbox) { position: relative; }
.filters :deep(.n-checkbox)::after { content: ""; position: absolute; inset: -10px 0; }
.allcols { z-index: 4; } /* 下面的欄位名稱那排（SortTable .colhead）不要蓋掉放大的範圍 */
.allcols::after { inset: -15px 0 -16px; }
.count { margin-left: auto; align-self: center; padding-right: 4px; }
.allcols { margin-left: 8px; font-size: var(--fs-small); }
@media (max-width: 600px) { .count { flex-basis: 100%; margin-left: 0; padding: 4px 4px 0; } }
.howto { line-height: 1.6; font-size: var(--fs-small); margin: 12px 0 0; }
.small { font-size: var(--fs-micro); }
.warn { color: var(--warn); }
</style>
