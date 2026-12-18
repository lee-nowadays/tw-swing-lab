<template>
  <MeTabs />
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }} <button @click="load">再試一次</button></div>
  <div v-else class="paper">
    <header class="head">
      <h1>模擬帳戶</h1>
      <p class="muted">網站每天收盤後照策略自己下單，隔一個交易日開盤成交，扣手續費和稅。不動真錢。</p>
    </header>

    <div v-if="d.error" class="banner">{{ d.error.date }} 的模擬帳戶沒更新成功，數字停在上一次。</div>

    <nav class="plans" aria-label="配法">
      <button v-for="a in choices" :key="a.id" :class="{ on: a.id === main }" :aria-pressed="a.id === main" @click="choose(a.id)">
        <span class="pn">{{ a.name }}</span>
        <span v-if="a.return != null" class="num" :class="sign(a.return)">{{ pct(a.return) }}</span>
      </button>
    </nav>

    <!-- 還沒開始 -->
    <div v-if="!acc?.started_on" class="card">
      <strong>{{ d.config.restart_pending ? "新的一輪還沒開始" : "模擬帳戶還沒開始" }}</strong>
      <p class="muted">下一次每天更新（交易日 18:30）會用那天收盤決定要買什麼，下一個交易日開盤成交。本金 {{ wan(d.config.capital) }} 萬，四種配法同一天一起開始。</p>
    </div>

    <template v-else>
      <div class="tiles">
        <div class="tile">
          <div class="k">現在淨值</div>
          <div class="v num">{{ wan(acc.equity, 1) }} 萬</div>
          <div class="d"><span :class="sign(acc.return)">{{ pct(acc.return, 2) }}</span>・{{ md(acc.started_on) }} 開始，本金 {{ wan(acc.capital) }} 萬</div>
        </div>
        <div class="tile">
          <div class="k">一直拿 0050</div>
          <div class="v num" :class="sign(bench?.return)">{{ pct(bench?.return, 2) }}</div>
          <div class="d">同一天、同樣本金開始</div>
        </div>
        <div class="tile">
          <div class="k">比 0050</div>
          <div class="v num" :class="sign(diff)">{{ diff == null ? "—" : `${diff > 0 ? "+" : ""}${(diff * 100).toFixed(2)} 點` }}</div>
          <div class="d">{{ diff == null ? "" : diff > 0.0005 ? "目前贏" : diff < -0.0005 ? "目前輸" : "差不多" }}・資料到 {{ md(det?.date) }}</div>
        </div>
      </div>

      <h2>{{ nextDay ? `${nextDay} 開盤` : "下個交易日開盤" }} <span class="count">收盤後自動排好的單</span></h2>
      <div class="card">
        <p v-if="!det.orders.length" class="muted none">不用動，照現在的部位拿著。</p>
        <div v-for="(o, k) in det.orders" :key="k" class="row">
          <div class="line">
            <span class="chip" :class="o.side">{{ o.side === "buy" ? "買" : "賣" }}</span>
            <RouterLink :to="`/stock/${o.stock_id}`" class="sid">{{ o.stock_id }} {{ o.name }}</RouterLink>
            <span class="amt num">{{ orderAmount(o) }}</span>
          </div>
          <div class="why">{{ o.reason }}<span class="sl">・{{ o.sleeve }}</span></div>
        </div>
      </div>

      <template v-if="series.length">
        <h2>淨值走勢</h2>
        <div class="card">
          <div class="muted small">藍線：{{ acc.name }}　灰線：一直拿 0050</div>
          <LineChart :series="series" :height="200" money />
        </div>
      </template>

      <h2>持倉 <span class="count">{{ md(det.date) }} 收盤</span></h2>
      <div class="card">
        <div v-for="p in det.positions" :key="p.stock_id" class="row">
          <div class="line">
            <RouterLink :to="`/stock/${p.stock_id}`" class="sid">{{ p.stock_id }} {{ p.name }}</RouterLink>
            <span class="amt num">{{ money(p.value) }}</span>
          </div>
          <div class="meta">
            <span>{{ money(p.shares) }} 股・成本 {{ price(p.cost) }}・現價 {{ price(p.close) }}</span>
            <span class="num" :class="sign(p.pnl_pct)">{{ signed(p.pnl) }}（{{ pct(p.pnl_pct) }}）</span>
          </div>
          <div class="meta muted">
            <span>{{ p.sleeves.join("、") }}・占 {{ pct0(p.weight) }}<template v-if="p.stop">・停損 {{ price(p.stop) }}</template></span>
            <span>{{ md(p.entry_date) }} 買</span>
          </div>
        </div>
        <div class="row">
          <div class="line"><span class="sid plain">現金</span><span class="amt num">{{ money(det.cash) }}</span></div>
          <div class="meta muted"><span>占 {{ pct0(det.cash / det.equity) }}</span></div>
        </div>
      </div>

      <h2>成交紀錄 <span class="count">{{ det.trade_count }} 筆・手續費和稅 {{ money(det.fees_total) }} 元<template v-if="det.dividends_total">・股利 {{ money(det.dividends_total) }} 元</template></span></h2>
      <div class="card">
        <p v-if="!det.trades.length" class="muted none">還沒有成交。第一筆會在開始後的下一個交易日開盤。</p>
        <template v-for="(g, k) in shownDays" :key="g.date">
          <div class="day" :class="{ first: k === 0 }">{{ md(g.date) }}</div>
          <div v-for="t in g.trades" :key="t.id" class="row">
            <div class="line">
              <span class="chip" :class="t.side">{{ SIDE[t.side] || t.side }}</span>
              <RouterLink :to="`/stock/${t.stock_id}`" class="sid">{{ t.stock_id }} {{ t.name }}</RouterLink>
              <span v-if="t.side === 'sell'" class="amt num" :class="sign(t.pnl)">{{ signed(t.pnl) }}</span>
              <span v-else-if="t.side === 'dividend'" class="amt num">+{{ money(t.pnl) }}</span>
            </div>
            <div v-if="t.side === 'buy' || t.side === 'sell'" class="meta">
              <span>{{ money(t.shares) }} 股 × {{ price(t.price) }} = {{ money(t.shares * t.price) }}</span>
              <span class="muted">費用 {{ money(t.fee) }}</span>
            </div>
            <div class="why">{{ t.reason }}<span v-if="t.sleeve" class="sl">・{{ t.sleeve }}</span></div>
          </div>
        </template>
        <button v-if="tradeDays.length > shownDays.length" class="more" @click="allDays = true">看更早的 {{ tradeDays.length - shownDays.length }} 天</button>
      </div>
    </template>

    <h2>四種配法一起跑 <span class="count">點一個看細節</span></h2>
    <div class="card list">
      <button v-for="a in d.accounts" :key="a.id" class="prow" :class="{ sel: a.id === main }" :disabled="a.benchmark" @click="choose(a.id)">
        <span class="pname">{{ a.name }}<span v-if="a.benchmark" class="muted">（對照）</span>
          <span class="muted bt" v-if="plansBt[a.id]">回測年化 {{ pct(plansBt[a.id].all?.cagr) }}、最大跌幅 {{ pct(plansBt[a.id].all?.max_drawdown, 0) }}</span>
        </span>
        <span class="num" :class="sign(a.return)">{{ pct(a.return, 2) }}</span>
      </button>
    </div>
    <p class="muted note">{{ acc?.description }}。回測數字是 2015 年到現在、扣過成本的結果，模擬帳戶跑一兩個月後可以拿來對照。</p>

    <h2>本金</h2>
    <div class="card">
      <form class="cap" @submit.prevent="restart">
        <label for="cap">本金（元）</label>
        <input id="cap" v-model="capInput" inputmode="numeric" />
        <button :disabled="saving">用這個本金重新開始</button>
      </form>
      <p class="muted small">重新開始時，四種配法都從下一次每天更新的收盤重來，舊的紀錄留在資料庫但不再顯示。只換上面看哪一種配法不會重來。</p>
      <p v-if="saveMsg" class="small" :class="{ error: saveErr }">{{ saveMsg }}</p>
    </div>

    <details class="card how">
      <summary>模擬怎麼算</summary>
      <ul>
        <li>每個交易日 18:30 更新資料後，照收盤價決定要買賣什麼；下一個交易日用開盤價成交，買貴、賣便宜各 0.1% 當作滑價。</li>
        <li>手續費 0.1425% 打 6 折、最低 20 元；賣出時證交稅 ETF 0.1%、個股 0.3%。可以買零股。</li>
        <li>開盤就漲停的不買、整天鎖跌停的賣不掉，留到下一天；開盤已經低於停損價的不買。</li>
        <li>個股收盤跌破停損價或出場均線，下一個交易日開盤賣。</li>
        <li>除權息當天把股利算進現金（實際要一個月左右才入帳，股利的稅和健保補充保費沒扣）；分割時調整股數。</li>
        <li>這裡不會送出任何真的單。之後要接真的券商，下單的開關由你自己打開。</li>
      </ul>
    </details>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import LineChart from "../components/LineChart.vue";
import { api, money, pct, price, sign } from "../api.js";
import { twDay } from "../when.js";
import plansJson from "../plans.json";

const d = ref(null);
const loading = ref(true);
const error = ref("");
const main = ref("stocks");
const capInput = ref("");
const saving = ref(false);
const saveMsg = ref("");
const saveErr = ref(false);
const allDays = ref(false);
const SIDE = { buy: "買", sell: "賣", dividend: "股利", split: "分割" };

const plansBt = plansJson.plans || {};
const choices = computed(() => (d.value?.accounts || []).filter((a) => !a.benchmark));
const acc = computed(() => d.value?.accounts.find((a) => a.id === main.value));
const bench = computed(() => d.value?.accounts.find((a) => a.benchmark));
const det = computed(() => d.value?.detail?.[main.value]);
const diff = computed(() => (acc.value?.return != null && bench.value?.return != null ? acc.value.return - bench.value.return : null));
const nextDay = computed(() => (det.value?.date ? twDay(det.value.date, d.value.calendar?.tw_holidays || []) : ""));
const series = computed(() => {
  const a = acc.value?.curve || [];
  if (a.length < 2) return [];
  const b = bench.value?.curve || [];
  return [
    { name: "0050", color: "--off", data: b.map((x) => ({ time: x.date, value: x.equity })) },
    { name: acc.value.name, color: "--on", data: a.map((x) => ({ time: x.date, value: x.equity })) },
  ];
});
const tradeDays = computed(() => {
  const out = [];
  for (const t of det.value?.trades || []) {
    if (!out.length || out.at(-1).date !== t.date) out.push({ date: t.date, trades: [] });
    out.at(-1).trades.push(t);
  }
  return out;
});
const shownDays = computed(() => (allDays.value ? tradeDays.value : tradeDays.value.slice(0, 10)));

const wan = (x, digits = 0) => (x == null ? "—" : (x / 1e4).toLocaleString("zh-TW", { maximumFractionDigits: digits, minimumFractionDigits: digits }));
const md = (s) => (s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : "—");
const pct0 = (x) => (x == null ? "—" : `${Math.round(x * 100)}%`);
const signed = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${money(x)}`);
function orderAmount(o) {
  if (o.side === "sell") return o.shares ? `全部 ${money(o.shares)} 股` : "全部";
  return o.value ? `約 ${money(o.value)} 元` : "";
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    d.value = await api.get("/paper");
    main.value = d.value.config.main;
    capInput.value = String(d.value.config.capital);
  } catch (e) {
    error.value = e.message;
  } finally {
    loading.value = false;
  }
}

async function choose(id) {
  if (id === main.value) return;
  main.value = id;
  try { await api.put("/paper", { main: id }); } catch { /* 只是記住先看哪個，存不了下次再選就好 */ }
}

async function restart() {
  const cap = Number(String(capInput.value).replace(/[,\s元]/g, ""));
  if (!(cap > 0)) { saveErr.value = true; saveMsg.value = "請填數字，例如 1000000"; return; }
  if (!window.confirm(`用 ${money(cap)} 元重新開始？現在的模擬紀錄會收起來，從下一次每天更新重來。`)) return;
  saving.value = true;
  try {
    await api.put("/paper", { capital: cap });
    saveErr.value = false;
    saveMsg.value = "好了，下一次每天更新（交易日 18:30）會用新本金開始。";
    await load();
  } catch (e) {
    saveErr.value = true;
    saveMsg.value = e.message;
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<style scoped>
.head h1 { font-size: 1.3rem; margin: 4px 4px 2px; }
.head p { margin: 0 4px 12px; }
.plans { display: flex; gap: 6px; overflow-x: auto; margin: 0 -2px 12px; padding: 2px; }
.plans button { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 8px 12px; min-width: 120px; text-align: left; }
.plans button.on { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
.plans .pn { font-size: 0.85rem; white-space: nowrap; }
.plans .num { font-size: 0.85rem; }
.tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 4px; }
.tile { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 12px; min-width: 0; }
.tile .k { color: var(--muted); font-size: 0.8rem; }
.tile .v { font-size: 1.25rem; font-weight: 700; margin: 2px 0; }
.tile .d { color: var(--muted); font-size: 0.78rem; }
@media (max-width: 480px) {
  .tiles { grid-template-columns: 1fr 1fr; }
  .tiles .tile:first-child { grid-column: 1 / -1; }
}
.row { padding: 10px 0; border-bottom: 1px solid var(--line); }
.row:first-child { padding-top: 0; }
.row:last-child { border-bottom: 0; padding-bottom: 0; }
.line { display: flex; align-items: center; gap: 8px; }
.sid { font-weight: 600; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sid.plain { color: var(--text); }
.amt { font-weight: 600; }
.meta { display: flex; justify-content: space-between; gap: 8px; font-size: 0.85rem; margin-top: 4px; }
.why { color: var(--muted); font-size: 0.85rem; margin-top: 4px; line-height: 1.45; }
.sl { white-space: nowrap; }
.none { margin: 0; }
.day { font-size: 0.8rem; color: var(--muted); font-weight: 600; margin: 14px 0 2px; }
.day.first { margin-top: 0; }
.chip.dividend, .chip.split { color: var(--on); }
.list { padding: 4px 16px; }
.prow { display: flex; width: 100%; justify-content: space-between; align-items: center; gap: 8px; border: 0; border-bottom: 1px solid var(--line);
  border-radius: 0; background: none; padding: 12px 0; text-align: left; }
.prow:last-child { border-bottom: 0; }
.prow.sel .pname { font-weight: 700; }
.prow:disabled { cursor: default; color: var(--text); }
.pname { display: flex; flex-direction: column; gap: 2px; }
.bt { font-size: 0.8rem; }
.note { margin: 6px 4px 0; font-size: 0.82rem; }
.small { font-size: 0.85rem; }
.cap { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.cap label { width: 100%; color: var(--muted); font-size: 0.85rem; }
.cap input { flex: 1; min-width: 140px; }
.how summary { cursor: pointer; font-weight: 600; }
.how ul { margin: 10px 0 0; padding-left: 20px; color: var(--muted); font-size: 0.88rem; line-height: 1.6; }
.more { display: block; width: 100%; margin-top: 10px; padding: 10px; border: 0; border-top: 1px solid var(--line); background: none; color: var(--accent); font: inherit; cursor: pointer; }
</style>
