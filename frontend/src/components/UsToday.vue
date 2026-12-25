<!-- 「今天」頁的美股那一邊：你的美股持倉、QQQ 規則現在的狀態、昨晚市場、下次開盤。只寫狀態，不叫人買賣 -->
<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }} <NButton size="small" @click="load(true)">再試一次</NButton></div>
  <template v-else>
    <header class="verdict">
      <h1>{{ headline }}</h1>
      <p class="muted dates"><template v-if="T.us">美股 {{ md(T.us.date) }} 收盤</template><template v-else>還沒有美股資料</template><template v-if="next">・下次開盤 {{ next }}（台灣時間）</template></p>
    </header>
    <p v-if="stale" class="stale-line">{{ stale }}</p>
    <p v-if="twTodo" class="card row">台股那邊有 {{ twTodo }} 件事要你看。<button type="button" class="link" @click="setMarket('tw')">切到台股</button></p>

    <div v-if="todos.length" class="card list todo1">
      <RouterLink v-for="x in todos" :key="x.key" :to="x.to" class="item todo">{{ x.text }} →</RouterLink>
    </div>

    <RouterLink v-if="total" to="/holdings" class="card mine">
      <span class="muted">你的美股持倉・{{ total.n }} 檔</span>
      <span class="money-big"><span class="cur">US$</span>{{ total.priced ? N(total.value, 2) : "—" }}</span>
      <span><span v-if="total.ret != null" class="pill num" :class="sign(total.ret)">{{ signedMoney(total.pnl, "US$") }} · {{ pct(total.ret) }}</span>
        <span class="muted small">{{ gapsText(total) }}</span></span>
    </RouterLink>
    <div v-else class="card"><p><b>還沒有登記美股</b></p><p class="muted">有買美股的話，到<RouterLink to="/holdings">持倉</RouterLink>記一筆，這裡就會有市值和賺賠。</p></div>

    <div class="card">
      <strong>規則現在怎麼說</strong>
      <p>{{ rule.line }}</p>
      <p v-if="T.us?.detail?.dist != null" class="dist"><DistanceBar :dist="T.us.detail.dist" :band="T.us.detail.band ?? 0.01" :state="Math.abs(T.us.detail.dist) < (T.us.detail.band ?? 0.01) ? 'warn' : T.us.on ? 'on' : 'off'" /><span class="muted small">中間那條是 200 日線</span></p>
      <p v-if="T.us?.detail?.qqq" class="muted small num">QQQ US${{ N(T.us.detail.qqq, 2) }}・200 日線 US${{ N(T.us.detail.ma200, 2) }}<template v-if="T.us.since">・{{ T.us.since }} 起{{ T.us.on ? "轉強" : "轉弱" }}</template></p>
      <p class="muted small">QQQ 收盤在 200 日線上 1% 以上是持有，下 1% 以下是放現金，中間不換。這是規則的狀態，不是叫你買賣。</p>
    </div>

    <div v-if="mine.length" class="card">
      <strong>你登記的美股</strong> <span class="muted small">現在的位置，不是買賣建議</span>
      <div v-for="r in mine" :key="r.stock_id" class="hrow">
        <RouterLink :to="stockLink(r.stock_id)"><b>{{ r.stock_id }}</b> {{ r.name }}</RouterLink>
        <span class="muted num">收盤 {{ r.close == null ? "—" : `US$${price(r.close)}` }}</span>
        <p v-for="l in r.lines" :key="l">{{ l }}</p>
      </div>
    </div>

    <RouterLink v-if="B" to="/us" class="card mkt">
      <strong>市場怎樣</strong>
      <p>{{ B }}</p>
      <span class="go">看美股市場 →</span>
    </RouterLink>
    <details v-if="notes.length" class="card notes"><summary class="muted">這次更新有 {{ notes.length }} 項要說明</summary><ul class="muted"><li v-for="n in notes" :key="n">{{ n }}</li></ul></details>
    <Terms :keys="['200 日線']" />
  </template>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import DistanceBar from "./DistanceBar.vue";
import Loading from "./Loading.vue";
import Terms from "./Terms.vue";
import { getUsScreener } from "./market/data.js";
import { N, md } from "./market/fmt.js";
import { api, getToday, pct, price, sign } from "../api.js";
import { gapsText, signedMoney, totals } from "../holdings.js";
import { holdingTodos } from "../look.js";
import { only, setMarket, stockLink } from "../market.js";
import { loadSettings, settings } from "../settings.js";
import { QQQ_FAMILY, holdingRuleCards, usRuleCard } from "../site.js";
import { loadTodo } from "../todo.js";
import { placeText, spDay, usHeadline, usStaleText } from "../us.js";
import { usSession } from "../when.js";

const T = ref(null), holdings = ref([]), board = ref(null), scr = ref(null), loading = ref(true), error = ref(""), twTodo = ref(0);
async function load(fresh = false) {
  loading.value = true; error.value = "";
  loadSettings(fresh);
  try { [T.value, holdings.value] = await Promise.all([getToday(fresh), api.get("/holdings")]); }
  catch (e) { error.value = `讀不到資料：${e.message}`; }
  loading.value = false;
  api.get("/us/dashboard").then((d) => { board.value = d; }).catch(() => {});
  getUsScreener().then((s) => { scr.value = s; }).catch(() => {});
  loadTodo().then((t) => { twTodo.value = t ? t.items.filter((x) => !x.us).length : 0; }).catch(() => {});
}
onMounted(() => load());

const rule = computed(() => { const u = T.value.us; return usRuleCard(u?.rule, u ? u.on : null, u?.detail?.dist ?? null, u?.detail?.band ?? 0.01, !!u?.detail?.changed); });
// 美股持倉裡要看一下的（碰到自己設的停損價）
const todos = computed(() => holdingTodos(only(holdings.value, "us")));
const headline = computed(() => (todos.value.length ? `美股有 ${todos.value.length} 件事要你看` : !T.value.us ? "美股資料還沒更新" : T.value.us.detail?.changed ? "QQQ 規則今天換了狀態" : "QQQ 規則沒有變化"));
const next = computed(() => usSession(T.value.us?.date, T.value.calendar?.us_holidays));
const total = computed(() => totals(only(holdings.value, "us"), settings.fee_discount).us || null);
const stale = computed(() => { const u = T.value.us; return u ? usStaleText(u.date, { stale: u.stale, expected: u.expected, failed_at: u.health?.failed_at }) : ""; });
const notes = computed(() => [...new Set([...(T.value.us?.health?.notes || []), ...(board.value?.fresh?.notes || [])])]);
// QQQ、QLD、TQQQ 看回測過的 QQQ 規則；其他美股沒有回測過的規則，只寫收盤在均線的哪一邊
const mine = computed(() => {
  const rules = holdingRuleCards(T.value.holding_rules, T.value.alerts), seen = new Map();
  for (const h of only(holdings.value, "us")) {
    const id = String(h.stock_id).toUpperCase(), s = scr.value?.byId.get(id);
    const x = seen.get(id) || { stock_id: id, name: h.name, close: h.close, lines: QQQ_FAMILY.has(id)
      ? (rules.find((r) => r.stock_id === id)?.lines || []).map((l) => l.replace(/（[^（）]*已移除）/, "")) : [placeText(s?.d50, s?.d200)] };
    seen.set(id, x);
  }
  return [...seen.values()];
});
const last = (v) => v?.at(-1);
const B = computed(() => { const d = board.value; return d ? `${usHeadline(spDay(d), last(d.breadth?.above50))}（${md(d.date)}）。` : ""; });
</script>

<style scoped>
.todo1 { border-left: 3px solid var(--accent); }
.list { padding: 0 16px; }
.item { display: block; color: var(--text); padding: 14px 0; border-bottom: 1px solid var(--line); }
.item:last-child { border-bottom: 0; }
.verdict { padding: 8px 4px 4px; }
.verdict h1 { font-size: var(--fs-h1); line-height: 1.3; margin: 0; }
.dates { margin: 6px 0 10px; }
.card p { margin: 6px 0 0; }
.dist { display: flex; align-items: center; gap: 10px; }
.notes ul { margin: 8px 0 0; padding-left: 20px; }
.small { font-size: var(--fs-small); }
.mine { display: grid; gap: 6px; color: var(--text); }
.mine .small { margin-left: 8px; }
.mkt { display: block; color: var(--text); }
.go { display: block; margin-top: 6px; color: var(--accent); }
.link { border: 0; background: none; padding: 0 4px; color: var(--accent); font: inherit; cursor: pointer; }
.hrow { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 2px 12px; padding: 10px 0 0; }
.hrow + .hrow { margin-top: 10px; border-top: 1px solid var(--line); }
.hrow a { color: var(--text); }
.hrow p { flex: 1 0 100%; margin: 2px 0 0; }
</style>
