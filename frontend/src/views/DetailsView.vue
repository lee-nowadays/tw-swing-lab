<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }}</div>
  <template v-else>
    <h2>10 組模擬組合（各 50 萬）</h2>
    <div class="card scroll">
      <table>
        <thead>
          <tr><th>組合</th><th>上線後</th><th>2015–21 年化</th><th>2022 後年化</th><th>最大跌幅</th></tr>
        </thead>
        <tbody>
          <tr v-for="p in d.portfolios" :key="p.id" :class="{ sel: p.id === selected }" @click="pick(p.id)">
            <td>{{ p.name }}<span v-if="keptMark(p.id)" class="kept">{{ keptMark(p.id) }}</span></td>
            <td :class="sign(p.live_return)">{{ pct(p.live_return) }}</td>
            <td :class="sign(bt(p, 'in_sample', 'cagr'))">{{ pct(bt(p, "in_sample", "cagr")) }}</td>
            <td :class="sign(bt(p, 'out_of_sample', 'cagr'))">{{ pct(bt(p, "out_of_sample", "cagr")) }}</td>
            <td>{{ pct(bt(p, "all", "max_drawdown"), 0) }}</td>
          </tr>
        </tbody>
      </table>
      <p class="muted">
        點一列看走勢。年化與最大跌幅是回測（已扣手續費、稅、滑價），2015–2021 用來找參數、2022 後用來驗證。
        <template v-if="d.backtest_meta?.data_through">回測資料到 {{ d.backtest_meta.data_through }}。</template>
        <template v-if="d.backtest_meta && !d.backtest_meta.has_stocks">個股型態還沒用完整資料回測。</template>
      </p>
    </div>

    <div v-if="detail" class="card">
      <strong>{{ current?.name }}</strong>
      <span class="muted">　{{ current?.description }}</span>
      <LineChart v-if="backtestSeries.length" :series="backtestSeries" />
      <template v-if="detail.equity.length > 1">
        <div class="muted sub">上線後每天的模擬淨值</div>
        <LineChart :series="liveSeries" :height="180" />
      </template>
      <div v-if="detail.positions.length" class="sub">
        <div class="muted">現在持有</div>
        <div v-for="p in detail.positions" :key="p.sid">{{ p.sid }}・{{ money(p.shares) }} 股・成本 {{ price(p.entry_price) }}・{{ p.entry_date }} 買</div>
      </div>
      <div v-if="detail.trades.length" class="sub">
        <div class="muted">最近成交</div>
        <div v-for="t in detail.trades.slice(0, 8)" :key="t.id">{{ t.date }} {{ t.side === "buy" ? "買" : "賣" }} {{ t.stock_id }} {{ price(t.price) }}・{{ t.reason }}</div>
      </div>
    </div>

    <h2>美股策略對照</h2>
    <div class="card scroll">
      <div v-if="!us" class="muted">讀不到美股資料。</div>
      <template v-else>
        <table>
          <thead>
            <tr><th>策略</th><th>今天</th><th>2000–21 年化</th><th>最大跌幅</th><th>2022 後年化</th><th>最大跌幅</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in us.backtest.strategies || []" :key="s.id" :class="{ main: s.main }">
              <td>{{ s.name }}</td>
              <td>{{ s.id in us.today ? `${Math.round((us.today[s.id] ?? 0) * 100)}%` : "—" }}</td>
              <td :class="sign(s.in_sample.cagr)">{{ pct(s.in_sample.cagr) }}</td>
              <td>{{ pct(s.in_sample.max_drawdown, 0) }}</td>
              <td :class="sign(s.out_of_sample.cagr)">{{ pct(s.out_of_sample.cagr) }}</td>
              <td>{{ pct(s.out_of_sample.max_drawdown, 0) }}</td>
            </tr>
          </tbody>
        </table>
        <div v-for="s in (us.backtest.strategies || []).filter((x) => x.id.endsWith('vol') || x.main)" :key="s.id + 'd'" class="muted sub">
          <strong>{{ s.name }}：</strong>{{ s.description }}平均持有 {{ Math.round(s.exposure * 100) }}%，每年調整約 {{ Math.round(s.changes_per_year) }} 次。
        </div>
        <p class="muted">
          「今天」是 {{ us.date || "—" }} 美股收盤算出的建議部位。回測已扣手續費和股息預扣稅；{{ us.backtest.note }}
          網站只用 QQQ 200 日線，另外兩個只做對照。
        </p>
        <template v-if="usSeries.length">
          <div class="muted sub">QQQ（藍）與 200 日線（橘）</div>
          <LineChart :series="usSeries" :height="220" />
        </template>
      </template>
    </div>

    <h2>規則</h2>
    <div class="card">
      <div v-if="d.etf_rule"><strong>ETF 新買點：</strong>{{ etfText }}</div>
      <div class="sub"><strong>美股：</strong>QQQ 收盤站上 200 日線 1% 以上持有 QQQ，跌破 200 日線 1% 以上賣出放現金，中間維持原狀；訊號隔一個美股交易日照做。</div>
      <div class="sub"><strong>個股型態：</strong></div>
      <div v-for="(p, k) in d.patterns" :key="k" class="muted">
        {{ p.kept ? "✓ 留下" : "✗ 不用" }}・{{ p.name }}
        （2015–21 年化 {{ pct(p.best.in_sample.cagr) }}，2022 後 {{ pct(p.best.out_of_sample.cagr) }}）
      </div>
      <div v-if="!Object.keys(d.patterns || {}).length" class="muted">還沒有完整資料的回測結果。</div>
    </div>

    <h2>個股走勢</h2>
    <div class="card">
      <form class="search" @submit.prevent="loadChart(stockInput)">
        <input v-model.trim="stockInput" placeholder="股票代號，例如 2330 或 QQQ" />
        <button class="primary">看圖</button>
      </form>
      <div v-if="chartError" class="error">{{ chartError }}</div>
      <template v-if="chart">
        <div class="sub"><strong>{{ chart.stock_id }} {{ chart.name }}</strong> <span class="muted">藍線 20 日線、橘線 60 日線，箭頭是系統列出的買點</span></div>
        <StockChart :data="chart" />
      </template>
    </div>
  </template>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import Loading from "../components/Loading.vue";
import LineChart from "../components/LineChart.vue";
import StockChart from "../components/StockChart.vue";
import { api, money, pct, price } from "../api.js";

const route = useRoute();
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
    { name: "QQQ", color: "#2563eb", data: h.filter((x) => x.qqq != null).map((x) => ({ time: x.date, value: x.qqq })) },
    { name: "200 日線", color: "#ea580c", data: h.filter((x) => x.ma200 != null).map((x) => ({ time: x.date, value: x.ma200 })) },
  ];
});

const bt = (p, period, key) => p.backtest?.[period]?.[key] ?? null;
const sign = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
const keptMark = (id) => (d.value.patterns?.[id] ? (d.value.patterns[id].kept ? " ✓" : "") : "");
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
  return m.length ? [{ name: "回測", color: "#2563eb", data: m.map(([k, v]) => ({ time: `${k}-01`, value: v })) }] : [];
});
const liveSeries = computed(() => [{ name: "模擬", color: "#16a34a",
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
.scroll { overflow-x: auto; }
tbody tr { cursor: pointer; }
tr.sel td { background: color-mix(in srgb, var(--accent) 8%, transparent); }
.kept { color: var(--green); }
tr.main td { font-weight: 600; }
.sub { margin-top: 12px; }
.search { display: flex; gap: 8px; }
.search input { flex: 1; }
</style>
