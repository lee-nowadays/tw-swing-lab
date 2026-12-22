<template>
  <MeTabs />
  <header class="head"><h1>策略回測</h1></header>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }}</div>
  <div v-else class="stack" :class="{ 'stock-first': fromStock }">
    <section class="stock">
      <h2>個股走勢</h2>
      <div class="card">
        <form class="search" @submit.prevent="loadChart(stockInput)">
          <StockPicker v-model="stockInput" placeholder="股票代號，例如 2330 或 QQQ" @pick="(s) => loadChart(s.stock_id)" />
          <NButton type="primary" attr-type="submit">看圖</NButton>
        </form>
        <div v-if="chartError" class="error sub">{{ chartError }}</div>
        <template v-if="chart">
          <div class="sub"><strong>{{ chart.stock_id }} {{ chart.name }}</strong></div>
          <div class="muted small">藍線 20 日線、琥珀線 60 日線。箭頭只畫還在算的型態：藍色「訊號」是照規則每天算的型態，琥珀色「模擬」只在模擬帳戶裡跑、不是買進建議；0050／00631L 上的灰色圓點「規則」是那天 ETF 換檔規則的狀態，不是買點，也不是對你真錢的建議；已經移除的型態不畫。K 線紅漲綠跌。</div>
          <StockChart :data="chart" />
        </template>
      </div>
    </section>

    <section class="rules">
      <h2>現在用的規則</h2>
      <div class="card rules-list">
        <div v-if="d.etf_rule"><span class="chip">台股 ETF</span>{{ etfText }}</div>
        <div><span class="chip">台股個股</span>
          <template v-if="liveNames.length">照規則每天算的型態：{{ liveNames.join("、") }}。</template>
          <template v-if="paperPats.length">模擬實驗中（模擬帳戶每天照跑，還不是真錢的建議）：<template v-for="(p, i) in paperPats" :key="p.name">{{ i ? "、" : "" }}{{ p.name }}<template v-if="p.experiment">（{{ deadlineText(p.experiment) }}）</template></template>，每天照自己的條件列出，跟大盤強弱無關。</template>
          <template v-if="!liveNames.length && !paperPats.length">目前沒有在算的型態，個股那份先空著。</template>
          <template v-if="removedNames.length">已移除（每天不算）：{{ removedNames.join("、") }}。</template>
        </div>
        <div><span class="chip">美股</span>QQQ 200 日線：QQQ 收盤在 200 日線上 1% 以上是持有狀態，下 1% 以下是放現金狀態，中間維持原狀。<span class="kept st-paper">{{ settings.qqq_follow === true ? "你說有照做" : settings.qqq_follow === false ? "你說沒有照做" : "待你確認有沒有照做" }}</span></div>
        <div v-for="r in research" :key="r.id"><span class="chip">研究中</span>{{ r.name }}：{{ r.text }}</div>
      </div>
    </section>

    <section class="ports">
      <h2>{{ d.portfolios.length }} 組回測對照組合 <span class="count">各 50 萬</span></h2>
      <p class="muted note">{{ src.portfolios }}{{ src.backtest }}</p>
      <div class="card list">
        <div class="legend muted">
          <span>每年平均（年化）：2015–21 找規則那段／2022 後驗證那段</span><span>最慘跌幅</span>
        </div>
        <template v-for="p in d.portfolios" :key="p.id">
        <button class="prow" :class="{ sel: p.id === selected }" @click="pick(p.id)">
          <span class="pname">{{ p.name }}<span v-if="STATUS[p.status]" class="kept" :class="'st-' + p.status">{{ STATUS[p.status] }}</span><span v-if="p.bucket_name" class="kept st-bucket">{{ p.bucket_name }}</span>
            <span v-if="p.live_return" class="muted live">上線後 <span :class="sign(p.live_return)">{{ pct(p.live_return) }}</span></span>
          </span>
          <span class="num cagr">
            <span :class="sign(bt(p, 'in_sample', 'cagr'))">{{ pct(bt(p, "in_sample", "cagr")) }}</span>
            <span class="sep">／</span>
            <span :class="sign(bt(p, 'out_of_sample', 'cagr'))">{{ pct(bt(p, "out_of_sample", "cagr")) }}</span>
          </span>
          <span class="num dd">{{ pct(bt(p, "all", "max_drawdown"), 0) }}</span>
        </button>
        <!-- 「七成跟規則、三成 0050」的模擬帳戶拿掉了，留成核心加衛星旁邊的對照線（個股那三成改放 0050） -->
        <div v-if="p.id === 'core_satellite' && refLine" class="prow static ref">
          <span class="pname muted">對照線：{{ refLine.name }}<span class="kept st-removed">帳戶已拿掉</span>
            <span class="muted live">個股那三成改放 0050，看個股有沒有加分；2015 到現在回測，資料到 {{ refLine.data_through }}</span></span>
          <span class="num cagr muted">全期 {{ pct(refLine.all?.cagr) }}</span>
          <span class="num dd">{{ pct(refLine.all?.max_drawdown, 0) }}</span>
        </div>
        </template>
      </div>
      <p class="muted note">
        點一組看走勢。回測已扣手續費、稅、滑價；2015–2021 用來找參數，2022 後用來驗證。
        <template v-if="d.backtest_meta?.data_through">資料到 {{ d.backtest_meta.data_through }}。</template>
        <template v-if="d.backtest_meta && !d.backtest_meta.has_stocks">個股型態還沒用完整資料回測。</template>
      </p>

      <div v-if="detail" class="card">
        <strong>{{ current?.name }}</strong>
        <div class="muted small">{{ current?.description }}</div>
        <template v-if="backtestSeries.length">
          <div class="muted small sub">回測淨值（對數刻度，起始 50 萬）</div>
          <LineChart :series="backtestSeries" log money />
        </template>
        <template v-if="detail.equity.length > 1">
          <div class="muted small sub">上線後每天的對照淨值（只供對照，不是實驗成績）</div>
          <LineChart :series="liveSeries" :height="180" money />
        </template>
        <div v-if="detail.positions.length" class="sub">
          <div class="muted small">現在持有</div>
          <div v-for="p in detail.positions" :key="p.sid">{{ p.sid }}・{{ money(p.shares) }} 股・成本 {{ price(p.entry_price) }}・{{ p.entry_date }} 買</div>
        </div>
        <div v-if="detail.trades.length" class="sub">
          <div class="muted small">最近成交</div>
          <div v-for="t in detail.trades.slice(0, 8)" :key="t.id">{{ t.date }} {{ t.side === "buy" ? "買" : "賣" }} {{ t.stock_id }} {{ price(t.price) }}・{{ t.reason }}</div>
        </div>
      </div>
    </section>

    <section class="us">
      <h2>美股策略對照</h2>
      <div v-if="!us" class="card muted">讀不到美股資料。</div>
      <template v-else>
        <div class="card list">
          <div class="legend muted"><span>策略</span><span>每年平均（年化）：2000–21／2022 後</span></div>
          <div v-for="s in us.backtest.strategies || []" :key="s.id" class="prow static" :class="{ main: s.main }">
            <span class="pname">{{ s.name }}<span v-if="STATUS[s.status]" class="kept" :class="'st-' + s.status">{{ STATUS[s.status] }}</span><span v-if="s.confirm" class="kept st-paper">{{ s.confirm }}</span><span v-if="s.bucket_name && s.status !== 'removed'" class="kept st-bucket">{{ s.bucket_name }}</span>
              <span class="muted live">最慘跌幅 {{ pct(s.in_sample.max_drawdown, 0) }}／{{ pct(s.out_of_sample.max_drawdown, 0) }}<template v-if="s.status !== 'removed' && s.id in us.today">・規則今天的部位 {{ Math.round((us.today[s.id] ?? 0) * 100) }}%</template></span>
              <span v-if="s.removed_note" class="muted live">{{ s.removed_note }}</span>
              <span v-else-if="s.experiment" class="muted live">{{ deadlineText(s.experiment) }}</span>
              <span v-if="s.note" class="muted live">{{ s.note }}</span>
            </span>
            <span class="num cagr">
              <span :class="sign(s.in_sample.cagr)">{{ pct(s.in_sample.cagr) }}</span><span class="sep">／</span><span :class="sign(s.out_of_sample.cagr)">{{ pct(s.out_of_sample.cagr) }}</span>
            </span>
          </div>
        </div>
        <div v-for="s in (us.backtest.strategies || []).filter((x) => (x.id.endsWith('vol') || x.main) && x.status !== 'removed')" :key="s.id + 'd'" class="muted note">
          <strong>{{ s.name }}：</strong>{{ s.description }}平均持有 {{ Math.round(s.exposure * 100) }}%，每年調整約 {{ Math.round(s.changes_per_year) }} 次。
        </div>
        <div v-for="r in usResearch" :key="r.id" class="prow static">
          <span class="pname">{{ r.name }}<span class="kept st-paper">研究中</span><span v-if="r.bucket_name" class="kept st-bucket">{{ r.bucket_name }}</span>
            <span class="muted live">{{ r.text }}</span></span>
        </div>
        <p class="muted note">
          「規則今天的部位」是 {{ us.date || "—" }} 美股收盤照規則算出來的部位，是規則的狀態，不是對你真錢的建議。回測已扣手續費和股息預扣稅；{{ us.backtest.note }}
          QQQ 200 日線你有沒有照做還待你確認（先不寫「實際下單」）；QLD 波動度版是模擬實驗，目前只每天算規則的部位，沒有含成本的模擬帳戶，正式成績 1 月起用重放算（看「前瞻檢查」）；TQQQ 波動度版已移除，每天不算，只留這一行歷史數字對照。這些美股數字是之前研究時算的，還沒在 1 月重新驗證。
        </p>
        <p v-if="b6" class="card plan"><strong>{{ b6.title }}</strong> <span class="kept st-bucket">{{ b6.label }}</span><br />{{ b6.text }}</p>
        <div v-if="usSeries.length" class="card">
          <div class="muted small">QQQ（藍）與 200 日線（琥珀）</div>
          <LineChart :series="usSeries" :height="220" />
        </div>
      </template>
    </section>

    <section class="pats">
      <h2>台股個股型態回測</h2>
      <div v-if="biases.length" class="card biases">
        <strong>這些回測數字會偏樂觀的地方</strong>
        <ul class="muted"><li v-for="b in biases" :key="b">{{ b }}</li></ul>
      </div>
      <div class="card list">
        <div class="legend muted"><span>型態・狀態</span><span>每年平均（年化）：2015–21／2022 起新資金重跑</span></div>
        <div v-for="(p, k) in shownPatterns" :key="k" class="prow static">
          <span class="pname">{{ p.name }}<span class="kept" :class="'st-' + statusOf(p)">{{ STATUS[statusOf(p)] }}</span><span v-if="p.bucket_name" class="kept st-bucket">{{ p.bucket_name }}</span>
            <span v-if="p.experiment" class="muted live">{{ deadlineText(p.experiment) }}</span>
            <span v-if="(p.status_reasons || []).length" class="muted live">{{ p.status_reasons.join("；") }}</span></span>
          <span class="num cagr"><span :class="sign(p.best.in_sample.cagr)">{{ pct(p.best.in_sample.cagr) }}</span><span class="sep">／</span><span :class="sign(p.best.out_of_sample.cagr)">{{ pct(p.best.out_of_sample.cagr) }}</span></span>
          <span class="num dd">{{ pct(p.best.out_of_sample.max_drawdown, 0) }}</span>
        </div>
        <div v-if="!Object.keys(shownPatterns).length" class="muted prow static">還沒有完整資料的回測結果。</div>
        <div v-for="r in research" :key="r.id" class="prow static">
          <span class="pname">{{ r.name }}<span class="kept st-paper">研究中</span><span v-if="r.bucket_name" class="kept st-bucket">{{ r.bucket_name }}</span>
            <span class="muted live">{{ r.text }}</span></span>
        </div>
      </div>
      <p v-if="b1" class="card plan"><strong>{{ b1.title }}</strong> <span class="kept st-bucket">{{ b1.label }}</span><br />{{ b1.text }}</p>
      <p v-if="removedNames.length" class="muted note">已移除（每天不算、不列候選）：{{ removedNames.join("、") }}。法人連續買超等全市場法人資料補完後，用同一組參數重驗一次，過了才進模擬實驗。</p>
      <details class="muted note"><summary>這些數字和標籤怎麼看</summary><p>{{ src.backtest }}每年平均（年化）：2015–21 找規則那段／2022 後驗證那段；跌幅是 2022 後最慘的一次。標籤「長期」＝一直拿著、不看訊號；「量化」＝照規則買賣。狀態：規則＝網站每天照算、在模擬裡照跑的規則，不是對你真錢的建議；模擬實驗＝模擬帳戶每天照跑，從登記日起到期限（期限寫在最上面那段），期滿過前瞻檢查才談真錢，沒過或中途表現太差就移除（看「前瞻檢查」）；基準＝只拿來比；移除＝每天不算；研究中＝1 月才跑，還不是模擬實驗。原因寫在每個型態下面。</p></details>
    </section>
    <!-- 你不在時兩位代定的研究設定（從今天頁搬來，試用回報：今天頁註記太多） -->
    <details v-if="otherDecisions.length" class="card decide-all">
      <summary class="muted">你不在時兩位 AI 審查角色代定的研究設定（{{ otherDecisions.length }} 項，只用在模擬）</summary>
      <dl>
        <template v-for="x in otherDecisions" :key="x.key">
          <dt>{{ x.title }} <span class="chip">{{ x.label }}</span></dt>
          <dd>{{ x.text }}<span v-if="laterNote(x.key)" class="muted"> {{ laterNote(x.key) }}</span></dd>
        </template>
      </dl>
    </details>
    <Terms :keys="['年化', '最大跌幅', '樣本內', '樣本外', '回測', '模擬實驗', '基準', '波動度版', '滑價', '200 日線']" />
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import StockPicker from "../components/StockPicker.vue";
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import LineChart from "../components/LineChart.vue";
import StockChart from "../components/StockChart.vue";
import { api, money, pct, price, sign } from "../api.js";
import plansJson from "../plans.json";
import { TODAY_KEYS, decisionItem, decisionsView, laterNote } from "../site.js";
import { deadlineText } from "../forward.js";
import Terms from "../components/Terms.vue";
import { loadSettings, settings } from "../settings.js";

const route = useRoute();
const fromStock = computed(() => !!route.query.stock);
const d = ref(null);
const loading = ref(true);
const error = ref("");
const selected = ref("");
const detail = ref(null);
const chart = ref(null);
const chartError = ref("");
const stockInput = ref("");
const us = ref(null);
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
const STATUS = { live: "規則", paper: "模擬實驗", benchmark: "基準", removed: "移除" };
const statusOf = (p) => (p && STATUS[p.status] ? p.status : p?.kept ? "live" : "removed");
const shownPatterns = computed(() => Object.fromEntries(Object.entries(d.value?.patterns || {})
  .filter(([, p]) => statusOf(p) !== "removed")));
const patsWith = (st) => Object.values(shownPatterns.value).filter((p) => statusOf(p) === st);
const liveNames = computed(() => patsWith("live").map((p) => p.name));
const paperPats = computed(() => patsWith("paper"));
const removedNames = computed(() => (d.value?.removed_patterns || []).map((p) => p.name));
// 研究中、1 月才跑的（台股營收加速 S4、美股多資產輪動 U1）：後端 siteinfo.research_rows
const research = computed(() => d.value?.research || []);
const usResearch = computed(() => us.value?.research || []);
const biases = computed(() => d.value?.backtest_meta?.known_biases || []);
// 三套數字的來源（後端 siteinfo.number_sources）：回測＝修正前的算法；對照組合＝只供對照，不是實驗成績
const src = computed(() => ({
  backtest: d.value?.sources?.backtest?.text || "回測數字是用修正前的算法算的，1 月重新驗證後更新。",
  portfolios: d.value?.sources?.portfolios?.text || "回測對照組合：每天照規則跑的對照，只供對照，不是實驗成績。",
}));
// 「七成跟規則、三成 0050」：模擬帳戶拿掉了，回測數字（plans.json）留成核心加衛星旁邊的對照線
const refLine = computed(() => plansJson.plans?.seventy || null);
// 代定事項放在對應的位置：b1（兩個新策略實驗延長）放型態回測、b6（QQQ 有沒有照做）放美股（後端 config/site_notice.json）
const b1 = computed(() => decisionItem(d.value?.decisions, "b1"));
const otherDecisions = computed(() => decisionsView(d.value?.decisions).items.filter((x) => !TODAY_KEYS.includes(x.key)));
const b6 = computed(() => decisionItem(d.value?.decisions, "b6"));
const current = computed(() => d.value?.portfolios.find((p) => p.id === selected.value));
const etfText = computed(() => {
  const r = d.value?.etf_rule;
  if (!r) return "";
  const off = r.off === "0050" ? "成 0050" : "成現金";
  if (r.kind === "ma") return `加權站上 ${r.n} 日線${r.band ? `（上下 ${r.band * 100}% 緩衝）` : ""}拿 ${r.on}，跌破換${off}`;
  if (r.kind === "cross") return `加權 ${r.fast} 日線在 ${r.n} 日線之上拿 ${r.on}，否則換${off}`;
  return `大盤分數 ≥ ${r.threshold} 拿 ${r.on}，否則換${off}`;
});
const backtestSeries = computed(() => {
  const m = detail.value?.backtest_monthly || [];
  return m.length ? [{ name: "回測", color: "--on", data: m.map(([k, v]) => ({ time: `${k}-01`, value: v })) }] : [];
});
const liveSeries = computed(() => [{ name: "模擬", color: "--on",
  data: (detail.value?.equity || []).map((e) => ({ time: e.date, value: e.equity })) }]);

async function pick(id) {
  selected.value = id;
  detail.value = null;
  try { detail.value = await api.get(`/portfolios/${id}`); } catch (e) { error.value = e.message; }
}
async function loadChart(sid) {
  if (!sid) return;
  chartError.value = "";
  try { chart.value = await api.get(`/chart/${encodeURIComponent(sid)}`); } catch (e) { chart.value = null; chartError.value = e.message; }
}
onMounted(async () => {
  loadSettings();
  try {
    d.value = await api.get("/portfolios");
    if (d.value.portfolios.length) pick(route.query.p || d.value.portfolios[0].id);
  } catch (e) { error.value = e.message; }
  try { us.value = await api.get("/us"); } catch { us.value = null; }
  loading.value = false;
  if (route.query.stock) { stockInput.value = route.query.stock; loadChart(route.query.stock); }
});
</script>

<style scoped>
.head { padding: 8px 4px 0; }
.head h1 { font-size: var(--fs-h1); margin: 0; }
.stack { display: flex; flex-direction: column; }
.stack .stock { order: 9; }
.stack.stock-first .stock { order: -1; }
.list { padding: 4px 16px; }
.legend { display: flex; justify-content: space-between; font-size: var(--fs-micro); padding: 8px 0 6px; border-bottom: 1px solid var(--line); }
.prow { display: grid; grid-template-columns: 1fr auto 52px; gap: 10px; align-items: center; width: 100%; text-align: left;
  border: 0; border-radius: 0; background: none; color: var(--text); padding: 12px 0; border-bottom: 1px solid var(--line); }
.prow:last-child { border-bottom: 0; }
.prow.sel { box-shadow: inset 3px 0 0 var(--on); padding-left: 10px; }
.prow.main .pname { font-weight: 700; }
.pname { min-width: 0; line-height: 1.35; }
.live { display: block; font-size: var(--fs-micro); }
.cagr { font-size: var(--fs-body); white-space: nowrap; }
.sep { color: var(--muted); margin: 0 2px; }
.dd { color: var(--muted); font-size: var(--fs-small); text-align: right; white-space: nowrap; }
.us .prow { grid-template-columns: 1fr auto; }
.kept { display: inline-block; white-space: normal; max-width: 100%; margin-left: 6px; font-size: var(--fs-micro); color: var(--on); border: 1px solid color-mix(in srgb, var(--on) 55%, transparent); border-radius: 999px; padding: 1px 6px; }
.kept.st-paper { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 55%, transparent); }
.kept.st-benchmark, .kept.st-removed { color: var(--muted); border-color: var(--line); }
.kept.st-bucket { color: var(--text); border-color: var(--line); }
.prow.ref { padding-left: 14px; font-size: var(--fs-small); }
.biases { font-size: var(--fs-small); line-height: 1.55; }
.biases ul { margin: 6px 0 0; padding-left: 20px; }
.note { margin: -4px 4px 12px; font-size: var(--fs-small); line-height: 1.5; }
.small { font-size: var(--fs-small); }
.sub { margin-top: 12px; }
.rules-list { display: grid; gap: 10px; line-height: 1.55; font-size: var(--fs-body); }
.rules-list .chip { margin-right: 8px; }
.search { display: flex; gap: 8px; }
.search input { flex: 1; }
.decide-all dl { margin: 10px 0 0; }
.decide-all dt { font-weight: 600; margin-top: 10px; }
.decide-all dd { margin: 4px 0 0; line-height: 1.5; font-size: var(--fs-small); }
</style>
