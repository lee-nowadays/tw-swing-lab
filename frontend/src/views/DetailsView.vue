<template>
  <MeTabs />
  <h1 class="hide">策略回測</h1>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">資料載入失敗：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="stack" :class="{ 'stock-first': fromStock }">
    <!-- 打開先看到規則和一直拿 0050 的數字；點一組，走勢在那一列下面打開（以前出現在畫面外，像沒反應） -->
    <section v-if="!market.us && ports.length" class="ports">
      <h2>策略與長期持有 0050 比較</h2>
      <div class="card list">
        <div class="legend"><span></span><span class="r">年化報酬率<br />2015–21／2022 後</span><span class="r">最大跌幅</span></div>
        <template v-for="p in ports" :key="p.id">
        <button class="prow" :class="{ sel: p.id === selected }" :aria-expanded="p.id === selected" @click="pick(p.id)">
          <span class="pname">{{ p.name }} <span v-if="STATUS[p.status]" class="kept" :class="'st-' + p.status">{{ STATUS[p.status] }}</span> <span v-if="p.bucket_name" class="kept st-bucket">{{ p.bucket_name }}</span>
            <span v-if="p.live_return" class="muted live">上線以來 <span :class="sign(p.live_return)">{{ pct(p.live_return) }}</span></span>
          </span>
          <span class="num cagr">
            <span :class="sign(bt(p, 'in_sample', 'cagr'))">{{ pct(bt(p, "in_sample", "cagr")) }}</span>
            <span class="sep">／</span>
            <span :class="sign(bt(p, 'out_of_sample', 'cagr'))">{{ pct(bt(p, "out_of_sample", "cagr")) }}</span>
          </span>
          <span class="num dd">{{ pct(bt(p, "all", "max_drawdown"), 0) }}</span>
        </button>
        <div v-if="p.id === selected" class="detail">
          <div class="muted">{{ plainReason(p.description) }}</div>
          <div v-if="detailError" class="error sub">走勢載入失敗。<NButton size="small" @click="loadDetail(p.id)">再試一次</NButton></div>
          <div v-else-if="!detail" class="muted sub">載入中…</div>
          <template v-else>
            <template v-if="backtestSeries.length">
              <div class="muted sub">回測淨值（初始資金 50 萬，對數刻度）</div>
              <LineChart :series="backtestSeries" log money />
            </template>
            <template v-if="detail.equity.length > 1">
              <div class="muted sub">上線後每日淨值（只供對照）</div>
              <LineChart :series="liveSeries" :height="180" money />
            </template>
            <div v-if="detail.positions.length" class="sub">
              <div class="muted">目前模擬持股</div>
              <div v-for="x in detail.positions" :key="x.sid">{{ x.sid }}・{{ money(x.shares) }} 股・均價 {{ price(x.entry_price) }}・{{ x.entry_date }} 買進</div>
            </div>
            <div v-if="detail.trades.length" class="sub">
              <div class="muted">近期模擬交易</div>
              <div v-for="t in detail.trades.slice(0, 8)" :key="t.id">{{ t.date }} {{ t.side === "buy" ? "買進" : "賣出" }} {{ t.stock_id }} {{ price(t.price) }}・{{ plainReason(t.reason) }}</div>
            </div>
          </template>
        </div>
        <!-- 「七成照規則、三成 0050」的模擬帳戶拿掉了，留成核心加衛星旁邊的對照線（個股那三成改放 0050） -->
        <div v-if="p.id === 'core_satellite' && refLine" class="prow static ref">
          <span class="pname muted">對照：ETF 轉換策略 70%＋0050 30%</span>
          <span class="num cagr muted">2022 後 {{ pct(refLine.out_of_sample?.cagr) }}</span>
          <span class="num dd">{{ pct(refLine.all?.max_drawdown, 0) }}</span>
        </div>
        </template>
      </div>
      <p v-if="d.backtest_meta?.data_through" class="muted note">資料日期 {{ d.backtest_meta.data_through }}</p>
      <p v-if="d.backtest_meta && !d.backtest_meta.has_stocks" class="warn note">個股型態還沒有用完整資料回測</p>
      <details v-if="biases.length" class="card biases">
        <summary>這些回測數字偏樂觀（看原因）</summary>
        <ul class="muted"><li>用歷史股價回測，初始資金各 50 萬，已扣除手續費、證交稅和滑價。</li><li>{{ src.backtest }}</li><li v-for="b in biases" :key="b">{{ b }}</li></ul>
      </details>
    </section>

    <section v-if="market.us || etfText || liveNames.length || paperPats.length" class="rules">
      <h2>目前策略</h2>
      <div class="card rules-list">
        <div v-if="!market.us && d.etf_rule"><span class="chip">台股 ETF</span>{{ etfText }}</div>
        <div v-if="!market.us && (liveNames.length || paperPats.length)"><span class="chip">台股個股</span>
          <template v-if="liveNames.length">使用中的型態：{{ liveNames.join("、") }}。</template>
          <template v-if="paperPats.length">{{ paperPats.map((p) => p.name).join("、") }}（模擬實驗，不是投資建議）。</template>
        </div>
        <div v-if="market.us"><span class="chip">美股</span>QQQ 200 日線策略：QQQ 收盤價高於 200 日線 1% 以上持有，低於 1% 以上持有現金，中間維持原狀。</div>
      </div>
    </section>

    <section v-if="market.us" class="us">
      <h2>美股策略比較</h2>
      <div v-if="usState === 'loading'" class="card muted">載入中…</div>
      <div v-else-if="!us" class="card muted">美股資料載入失敗。<NButton size="small" @click="loadUs">再試一次</NButton></div>
      <template v-else>
        <div class="card list">
          <div class="legend"><span></span><span class="r">年化報酬率<br />2000–21／2022 後</span></div>
          <div v-for="s in us.backtest.strategies || []" :key="s.id" class="prow static" :class="{ main: s.main }">
            <span class="pname">{{ s.name }} <span v-if="STATUS[s.status]" class="kept" :class="'st-' + s.status">{{ STATUS[s.status] }}</span> <span v-if="s.bucket_name && s.status !== 'removed'" class="kept st-bucket">{{ s.bucket_name }}</span>
              <span class="muted live">最大跌幅 {{ pct(s.in_sample.max_drawdown, 0) }}／{{ pct(s.out_of_sample.max_drawdown, 0) }}<template v-if="s.status !== 'removed' && s.id in us.today">・今日策略持股 {{ Math.round((us.today[s.id] ?? 0) * 100) }}%</template></span>
              <span v-if="s.experiment" class="muted live">{{ deadlineText(s.experiment) }}</span>
            </span>
            <span class="num cagr">
              <span :class="sign(s.in_sample.cagr)">{{ pct(s.in_sample.cagr) }}</span><span class="sep">／</span><span :class="sign(s.out_of_sample.cagr)">{{ pct(s.out_of_sample.cagr) }}</span>
            </span>
          </div>
          <div v-for="r in usResearch" :key="r.id" class="prow static wide">
            <span class="pname">{{ r.name }} <span class="kept st-paper">研究中</span> <span v-if="r.bucket_name" class="kept st-bucket">{{ r.bucket_name }}</span>
              <span class="muted live">{{ r.text }}</span></span>
          </div>
        </div>
        <details class="card biases">
          <summary>美股策略說明</summary>
          <p v-for="s in usHow" :key="s.id" class="muted"><strong>{{ s.name }}：</strong>{{ s.description }}平均持股比重 {{ Math.round(s.exposure * 100) }}%，每年調整約 {{ Math.round(s.changes_per_year) }} 次。{{ s.note }}</p>
        </details>
        <details class="card biases">
          <summary>數據與標籤說明</summary>
          <p class="muted">「今日策略持股」是 {{ us.date || "—" }} 美股收盤後的策略狀態。QLD、TQQQ 上市前的數據是推估的。</p>
          <p class="muted">年化報酬率：左邊是 2000 到 2021 年（用來制定策略），右邊是 2022 年以後（用來驗證）。報酬率越高，最大跌幅通常也越大。</p>
          <p class="muted">策略＝每天計算，不是投資建議；模擬實驗＝觀察中，期滿通過檢查後再評估；基準＝長期持有，用來比較；移除＝不再使用，數據留著對照。波動度版＝市場波動越大，持股比重越低。</p>
        </details>
        <div v-if="usSeries.length" class="card">
          <div class="muted">藍線：QQQ　黃線：200 日線</div>
          <LineChart :series="usSeries" :height="220" />
        </div>
      </template>
    </section>

    <section v-if="!market.us && (Object.keys(shownPatterns).length || research.length)" class="pats">
      <h2>台股個股型態回測</h2>
      <div class="card list">
        <div class="legend"><span></span><span class="r">年化報酬率<br />2015–21／2022 起重算</span><span class="r">2022 後最大跌幅</span></div>
        <div v-for="(p, k) in shownPatterns" :key="k" class="prow static">
          <span class="pname">{{ p.name }} <span class="kept" :class="'st-' + statusOf(p)">{{ STATUS[statusOf(p)] }}</span> <span v-if="p.bucket_name" class="kept st-bucket">{{ p.bucket_name }}</span>
            <span v-if="p.experiment" class="muted live">{{ deadlineText(p.experiment) }}</span></span>
          <span class="num cagr"><span :class="sign(p.best.in_sample.cagr)">{{ pct(p.best.in_sample.cagr) }}</span><span class="sep">／</span><span :class="sign(p.best.out_of_sample.cagr)">{{ pct(p.best.out_of_sample.cagr) }}</span></span>
          <span class="num dd">{{ pct(p.best.out_of_sample.max_drawdown, 0) }}</span>
        </div>
        <div v-if="!Object.keys(shownPatterns).length" class="muted prow static wide">尚無完整資料的回測結果。</div>
        <div v-for="r in research" :key="r.id" class="prow static wide">
          <span class="pname">{{ r.name }} <span class="kept st-paper">研究中</span> <span v-if="r.bucket_name" class="kept st-bucket">{{ r.bucket_name }}</span>
            <span class="muted live">{{ r.text }}</span></span>
        </div>
      </div>
      <details class="card biases"><summary>數據與標籤說明</summary>
        <p class="muted">年化報酬率：左邊是制定策略用的歷史期間，右邊是 2022 年以後的驗證期間。最上面表格的 2022 後數據是從 2015 年連續算下來，這張表是從 2022 年用新的資金重新算，所以同一個型態的數據會不同。</p>
        <p class="muted">{{ src.portfolios }}標籤：長期＝長期持有，不看訊號買賣；量化＝依策略買賣。策略＝每天計算，不是投資建議；模擬實驗＝模擬帳戶每天執行，期滿通過檢查後才考慮用真的錢；基準＝只用來比較；移除＝不再計算。</p>
        <template v-for="(p, k) in shownPatterns" :key="k"><p v-if="(p.status_reasons || []).length" class="muted">{{ p.name }}：{{ p.status_reasons.join("；") }}。</p></template>
        <p v-if="removedNames.length" class="muted">已移除（不再計算）：{{ removedNames.join("、") }}。</p>
      </details>
    </section>
    <!-- 你不在時兩位代定的研究設定。1 月才上線的、GitHub 書籤、股息修正版、歷史價格、QQQ 有沒有照做不列在網站上，全文在 docs/decided-settings.md -->
    <details v-if="!market.us && otherDecisions.length" class="card decide-all">
      <summary class="muted">模擬帳戶設定（{{ otherDecisions.length }} 項）</summary>
      <dl>
        <template v-for="x in otherDecisions" :key="x.key">
          <dt>{{ x.title }} <span class="chip">{{ x.label }}</span></dt>
          <dd>{{ x.text }}</dd>
        </template>
      </dl>
    </details>
    <Terms :keys="['年化', '最大跌幅', '樣本內', '樣本外', '回測', '模擬實驗', '基準', '波動度版', '滑價', '200 日線']" />

    <section class="stock">
      <h2>個股走勢</h2>
      <div class="card">
        <form class="search" @submit.prevent="find">
          <StockPicker v-model="stockInput" :market="market.cur" :placeholder="market.us ? '代號或名稱，例如 QQQ、輝達' : '代號或名稱，例如 2330'" @pick="(s) => loadChart(s.stock_id)" />
          <NButton type="primary" attr-type="submit">查詢</NButton>
        </form>
        <div v-if="chartError" class="error sub">{{ chartError }}</div>
        <template v-if="chart">
          <div class="sub"><strong>{{ chart.stock_id }} {{ chart.name }}</strong></div>
          <div class="keys"><span><i class="k20" />20 日線</span><span><i class="k60" />60 日線</span><span v-if="(chart.signals || []).length">圖上標記不是買進建議</span></div>
          <StockChart :data="chart" />
        </template>
      </div>
    </section>
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import StockPicker from "../components/StockPicker.vue";
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import LineChart from "../components/LineChart.vue";
import StockChart from "../components/StockChart.vue";
import { api, money, pct, price, sign } from "../api.js";
import plansJson from "../plans.json";
import { LATER_KEYS, TODAY_KEYS, decisionsView } from "../site.js";
import { deadlineText } from "../forward.js";
import { plainReason } from "../paper.js";
import Terms from "../components/Terms.vue";
import { market } from "../market.js";
import { resolveStock } from "../stocks.js";

const route = useRoute();
const fromStock = computed(() => !!route.query.stock);
const d = ref(null);
const loading = ref(true);
const error = ref("");
const selected = ref("");
const detail = ref(null);
const detailError = ref(false);
const chart = ref(null);
const chartError = ref("");
watch(() => market.cur, () => { chart.value = null; chartError.value = ""; stockInput.value = ""; }); // 換另一邊：上一張圖收掉
const stockInput = ref("");
const us = ref(null);
const usState = ref("loading");
const usSeries = computed(() => {
  const h = us.value?.history || [];
  if (!h.length) return [];
  return [
    { name: "QQQ", color: "--on", data: h.filter((x) => x.qqq != null).map((x) => ({ time: x.date, value: x.qqq })) },
    { name: "200 日線", color: "--warn", data: h.filter((x) => x.ma200 != null).map((x) => ({ time: x.date, value: x.ma200 })) },
  ];
});

const bt = (p, period, key) => p.backtest?.[period]?.[key] ?? null;
// 狀態只有四種：live＝規則（網站每天照算、模擬裡照跑；不是對真錢的建議）、paper＝模擬實驗（有登記日和期限）、
// benchmark＝基準、removed＝移除。
// 後端已經把舊的回測結果（live／watch／out 或只有 kept）換好，也把移除的型態拿掉；這裡再保險一次
const STATUS = { live: "策略", paper: "模擬實驗", benchmark: "基準", removed: "移除" };
const statusOf = (p) => (p && STATUS[p.status] ? p.status : p?.kept ? "live" : "removed");
const shownPatterns = computed(() => Object.fromEntries(Object.entries(d.value?.patterns || {})
  .filter(([, p]) => statusOf(p) !== "removed")));
const patsWith = (st) => Object.values(shownPatterns.value).filter((p) => statusOf(p) === st);
const liveNames = computed(() => patsWith("live").map((p) => p.name));
const paperPats = computed(() => patsWith("paper"));
const removedNames = computed(() => (d.value?.removed_patterns || []).map((p) => p.name));
// 研究中、還沒有結論的：後端 siteinfo.research_rows（現在沒有）
const research = computed(() => d.value?.research || []);
const usResearch = computed(() => us.value?.research || []);
const biases = computed(() => d.value?.backtest_meta?.known_biases || []);
// 三套數字的來源（後端 siteinfo.number_sources）：回測＝修正前的算法；對照組合＝只供對照，不是實驗成績
const src = computed(() => ({
  backtest: d.value?.sources?.backtest?.text || "回測數據採用修正前的計算方式，重新驗證後才會更新。",
  portfolios: d.value?.sources?.portfolios?.text || "回測對照組合：每天依策略計算，只供對照，不是模擬實驗的績效。",
}));
// 「七成照規則、三成 0050」：模擬帳戶拿掉了，回測數字（plans.json）留成核心加衛星旁邊的對照線
const refLine = computed(() => plansJson.plans?.seventy || null);
// 不列：今天頁那兩項、1 月才上線的（LATER_KEYS）、GitHub 書籤（b2）、股息修正版（b3，早就上線）、
// 歷史價格（b4，改成每週自動下載）、QQQ 有沒有照做（b6，使用者 12/22：不要問）
const HIDDEN = [...TODAY_KEYS, ...LATER_KEYS, "b2", "b3", "b4", "b6"];
const otherDecisions = computed(() => decisionsView(d.value?.decisions).items.filter((x) => !HIDDEN.includes(x.key)));
// 規則和一直拿 0050 排最前面，其他照後端的順序
const FIRST = ["etf", "hold_0050"];
const ports = computed(() => {
  // 個股型態下面另有一張表（2022 起重跑），這裡不再列一次，兩個數字不一樣會不知道信哪個
  const all = (d.value?.portfolios || []).filter((p) => !(p.id in shownPatterns.value));
  return [...FIRST.map((id) => all.find((p) => p.id === id)).filter(Boolean), ...all.filter((p) => !FIRST.includes(p.id))];
});
const usHow = computed(() => (us.value?.backtest?.strategies || []).filter((x) => (x.id.endsWith("vol") || x.main) && x.status !== "removed"));
const etfText = computed(() => {
  const r = d.value?.etf_rule;
  if (!r) return "";
  const on = `積極（持有 ${r.on === "00631L" ? "00631L，2 倍槓桿" : r.on}）`;
  const off = r.off === "0050" ? "保守（持有 0050）" : "保守（持有現金）";
  if (r.kind === "ma" && r.band) return `加權指數高於 ${r.n} 日線 ${r.band * 100}% 以上是${on}，低於 ${r.band * 100}% 以上是${off}，中間維持原狀。`;
  if (r.kind === "ma") return `加權指數站上 ${r.n} 日線是${on}，跌破是${off}。`;
  if (r.kind === "cross") return `加權指數 ${r.fast} 日線高於 ${r.n} 日線是${on}，不然就是${off}。`;
  return `大盤分數 ≥ ${r.threshold} 是${on}，不然就是${off}。`;
});
const backtestSeries = computed(() => {
  const m = detail.value?.backtest_monthly || [];
  return m.length ? [{ name: "回測", color: "--on", data: m.map(([k, v]) => ({ time: `${k}-01`, value: v })) }] : [];
});
const liveSeries = computed(() => [{ name: "模擬", color: "--on",
  data: (detail.value?.equity || []).map((e) => ({ time: e.date, value: e.equity })) }]);

// 快速換兩組、兩檔時，前一個比較慢回來要丟掉，不然標題和圖對不起來
function pick(id) {
  if (selected.value === id) { selected.value = ""; return; }
  selected.value = id;
  loadDetail(id);
}
async function loadDetail(id) {
  detail.value = null;
  detailError.value = false;
  try {
    const r = await api.get(`/portfolios/${id}`);
    if (selected.value === id) detail.value = r;
  } catch { if (selected.value === id) detailError.value = true; }
}
let chartSeq = 0;
async function loadChart(sid, my = ++chartSeq) {
  if (!sid) return;
  chartError.value = "";
  try {
    const r = await api.get(`/chart/${encodeURIComponent(sid)}`);
    if (my === chartSeq) chart.value = r;
  } catch (e) { if (my === chartSeq) { chart.value = null; chartError.value = e.message; } }
}
// 打名字直接按「看圖」：先換成代號；換不到、但看起來是代號的（沒列在清單上的美股），照打的字查
async function find() {
  const t = stockInput.value.trim();
  if (!t) return;
  const my = ++chartSeq;
  let down = false;
  const s = await resolveStock(t, market.cur).catch(() => { down = true; return null; });
  if (my !== chartSeq) return;
  if (s) stockInput.value = s.stock_id;
  else if (!/^[\w.-]+$/.test(t)) { chart.value = null; chartError.value = down ? "連線失敗，請稍後再試。" : `查無「${t}」，請從清單選擇。`; return; }
  loadChart(s ? s.stock_id : t, my);
}
async function loadUs() {
  usState.value = "loading";
  try { us.value = await api.get("/us"); } catch { us.value = null; }
  usState.value = "done";
}
async function load() {
  loading.value = true;
  error.value = "";
  try {
    d.value = await api.get("/portfolios");
    if (route.query.p) pick(route.query.p);
  } catch (e) { error.value = e.message; }
  loading.value = false;
}
onMounted(() => {
  load();
  loadUs();
  if (route.query.stock) { stockInput.value = route.query.stock; loadChart(route.query.stock); }
});
</script>

<style scoped>
.head { padding: 8px 4px 0; }
.head h1 { font-size: var(--fs-h1); margin: 0; }
.stack { display: flex; flex-direction: column; }
.stack > section:first-of-type h2 { margin-top: 12px; }
.stack.stock-first .stock { order: -1; }
.list { padding: 4px 16px; }
/* 標題列和每一列同一組欄寬，標題才會對在數字上面；用 rem 是因為兩邊字級不同 */
.legend, .prow { display: grid; grid-template-columns: minmax(0, 1fr) 8.6rem 3.2rem; gap: 10px; }
.us .legend, .us .prow { grid-template-columns: minmax(0, 1fr) 8.6rem; }
.stack .prow.wide { grid-template-columns: 1fr; }
.legend { align-items: end; font-size: var(--fs-micro); line-height: 16px; color: var(--muted); padding: 8px 0 6px; border-bottom: 1px solid var(--line); }
.legend .r { text-align: right; }
.prow { align-items: center; width: 100%; text-align: left;
  border: 0; border-radius: 0; background: none; color: var(--text); padding: 12px 0; border-bottom: 1px solid var(--line); }
.prow:last-child { border-bottom: 0; }
.prow.sel { box-shadow: inset 3px 0 0 var(--on); padding-left: 10px; }
.prow.main .pname { font-weight: 700; }
.pname { min-width: 0; line-height: 1.35; }
.live { display: block; font-size: var(--fs-micro); font-weight: 400; }
.cagr { font-size: var(--fs-body); white-space: nowrap; text-align: right; }
.sep { color: var(--muted); margin: 0 2px; }
.dd { color: var(--muted); font-size: var(--fs-small); text-align: right; white-space: nowrap; }
.detail { padding: 12px 0 16px; border-bottom: 1px solid var(--line); min-width: 0; }
.kept { display: inline-block; white-space: normal; max-width: 100%; margin-right: 2px; font-size: var(--fs-micro); color: var(--on); border: 1px solid color-mix(in srgb, var(--on) 55%, transparent); border-radius: 999px; padding: 1px 6px; }
.kept.st-paper { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 55%, transparent); }
.kept.st-benchmark, .kept.st-removed { color: var(--muted); border-color: var(--line); }
.kept.st-bucket { color: var(--text); border-color: var(--line); }
.prow.ref { padding-left: 14px; font-size: var(--fs-small); }
.prow.ref .cagr { font-size: var(--fs-small); }
.biases summary { cursor: pointer; font-size: var(--fs-small); }
.biases ul { margin: 10px 0 0; padding-left: 20px; line-height: 1.55; }
.biases p { margin: 10px 0 0; line-height: 1.55; }
.note { margin: -4px 4px 12px; font-size: var(--fs-small); line-height: 1.5; }
.sub { margin-top: 12px; }
.rules-list { display: grid; gap: 10px; line-height: 1.55; font-size: var(--fs-body); }
.rules-list .chip { margin-right: 8px; }
.search { display: flex; gap: 8px; }
.keys { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: var(--fs-micro); color: var(--muted); margin: 4px 0; }
.keys i { display: inline-block; width: 14px; height: 3px; border-radius: 2px; vertical-align: middle; margin-right: 5px; }
.k20 { background: var(--on); } .k60 { background: var(--warn); }
.decide-all summary { cursor: pointer; }
.decide-all dl { margin: 10px 0 0; }
.decide-all dt { font-weight: 600; margin-top: 10px; }
.decide-all dd { margin: 4px 0 0; line-height: 1.5; font-size: var(--fs-small); }
</style>
