<!-- 「今天」頁的美股那一邊：你的美股持倉、QQQ 規則現在的狀態、昨晚市場、下次開盤。只寫狀態，不叫人買賣 -->
<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }} <NButton size="small" @click="load(true)">再試一次</NButton></div>
  <template v-else>
    <header class="verdict">
      <h1>{{ headline }}</h1>
      <p class="muted dates"><template v-if="T.us">美股 {{ md(T.us.date) }} 收盤</template><template v-if="next">・下次開盤 {{ next }}（台灣時間）</template></p>
    </header>
    <p v-if="stale" class="stale-line">{{ stale }}</p>
    <p v-if="twTodo" class="card row">台股那邊有 {{ twTodo }} 件事要你看。<button type="button" class="link" @click="setMarket('tw')">切到台股</button></p>

    <div v-if="todos.length" class="card list todo1">
      <RouterLink v-for="x in todos" :key="x.key" :to="x.to" class="item todo">{{ x.text }} →</RouterLink>
    </div>

    <RouterLink v-if="total" to="/holdings" class="card mine">
      <span class="muted">你的美股持倉・{{ total.n }} 檔</span>
      <span class="money-big"><span class="cur">US$</span>{{ total.priced ? N(total.value, 2) : "—" }}</span>
      <span class="pills"><span v-if="day" class="pill num" :class="sign(roundIn(day.pnl, 'US$'))">{{ nearDay(day.day) }} {{ signedIn(day.pnl, "US$") }}<template v-if="day.ret != null"> · {{ pct(day.ret, 2) }}</template></span>
        <span v-if="total.ret != null" class="pill num" :class="sign(total.ret)">{{ day ? "累計" : "賺賠" }} {{ signedMoney(total.pnl, "US$") }} · {{ pct(total.ret) }}</span>
        <span v-if="gapsText(total, day)" class="muted small">{{ gapsText(total, day) }}</span></span>
    </RouterLink>
    <RouterLink v-else to="/holdings" class="card none">還沒有登記美股<span class="go">登記 →</span></RouterLink>

    <!-- 跟台股那邊的「ETF 換檔規則」同一種排法：一行寫現在拿什麼。沒登記 QQQ、QLD、TQQQ 的不顯示：12/27 三個第一次看的人都以為是叫他換成 QQQ（規則內容在策略回測的美股） -->
    <div v-if="T.us && hasQqq" class="card row2"><strong>QQQ 規則</strong><b>{{ rule.state == null ? "讀不到" : rule.state === "持有" ? "拿 QQQ" : "放現金" }}</b></div>

    <div v-if="mine.length" class="card">
      <strong>你登記的美股</strong>
      <div v-for="r in mine" :key="r.stock_id" class="hrow">
        <RouterLink :to="stockLink(r.stock_id)"><b>{{ r.stock_id }}</b> {{ r.name }}</RouterLink>
        <span class="muted num">收盤 {{ r.close == null ? "—" : `US$${price(r.close)}` }}</span>
        <p v-for="l in r.lines" :key="l">{{ l }}</p>
      </div>
    </div>

    <!-- 以下是 Claude 看的（full.js）：市場怎樣在「市場」那頁就有 -->
    <RouterLink v-if="full.on && B" to="/us" class="card mkt">
      <strong>市場怎樣</strong>
      <p>{{ B }}</p>
      <span class="go">看美股市場 →</span>
    </RouterLink>
    <details v-if="full.on && notes.length" class="card notes"><summary class="muted">這次更新有 {{ notes.length }} 項要說明</summary><ul class="muted"><li v-for="n in notes" :key="n">{{ n }}</li></ul></details>
    <Terms :keys="['200 日線']" v-if="full.on" />
  </template>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import Loading from "./Loading.vue";
import Terms from "./Terms.vue";
import { getUsScreener } from "./market/data.js";
import { N, md } from "./market/fmt.js";
import { api, getToday, pct, price, sign } from "../api.js";
import { nearDay } from "../dates.js";
import { full } from "../full.js";
import { dayTotal, gapsText, roundIn, signedIn, signedMoney, totals } from "../holdings.js";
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

const hasQqq = computed(() => only(holdings.value, "us").some((h) => QQQ_FAMILY.has(h.stock_id)));
const rule = computed(() => { const u = T.value.us; return usRuleCard(u?.rule, u ? u.on : null, null); });
// 美股持倉裡要看一下的（碰到自己設的停損價）
const todos = computed(() => holdingTodos(only(holdings.value, "us")));
const headline = computed(() => (todos.value.length ? `美股有 ${todos.value.length} 件事要你看` : !T.value.us ? "還沒有美股資料" : hasQqq.value && T.value.us.detail?.changed ? "QQQ 規則今天換了" : "美股今天沒有要你看的事"));
const next = computed(() => usSession(T.value.us?.date, T.value.calendar?.us_holidays, Date.now()));
const total = computed(() => totals(only(holdings.value, "us"), settings.fee_discount).us || null), day = computed(() => dayTotal(only(holdings.value, "us")));
const stale = computed(() => { const u = T.value.us; return u ? usStaleText(u.date, { stale: u.stale, expected: u.expected, failed_at: u.health?.failed_at }) : ""; });
const notes = computed(() => [...new Set([...(T.value.us?.health?.notes || []), ...(board.value?.fresh?.notes || [])])]);
// QQQ、QLD、TQQQ 看回測過的 QQQ 規則；其他美股沒有回測過的規則，只寫收盤在均線的哪一邊
const mine = computed(() => {
  const rules = holdingRuleCards(T.value.holding_rules, T.value.alerts), seen = new Map();
  for (const h of only(holdings.value, "us")) {
    const id = String(h.stock_id).toUpperCase(), s = scr.value?.byId.get(id);
    const x = seen.get(id) || { stock_id: id, name: h.name, close: h.close, lines: QQQ_FAMILY.has(id)
      ? (rules.find((r) => r.stock_id === id)?.lines || []).map((l) => l.replace(/（[^（）]*已移除）/, "")) : scr.value ? [placeText(s?.d50, s?.d200)] : [] }; // 選股表還沒讀到、或讀不到：不寫，不能說「還沒有均線資料」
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
.row2 { display: flex; justify-content: space-between; gap: 12px; }
.row2 > strong { font-weight: 400; }
.notes ul { margin: 8px 0 0; padding-left: 20px; }
.small { font-size: var(--fs-small); }
.mine { display: grid; gap: 6px; color: var(--text); }
.pills { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; }
.mkt { display: block; color: var(--text); }
.go { display: block; margin-top: 6px; color: var(--accent); }
.link { border: 0; background: none; min-height: 44px; margin: -11px 0; padding: 0 4px; color: var(--accent); font: inherit; cursor: pointer; }
.hrow { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 0 12px; padding: 4px 0 0; }
.hrow + .hrow { margin-top: 8px; border-top: 1px solid var(--line); }
.hrow a { display: flex; align-items: center; gap: 4px; min-height: 44px; color: var(--text); }
.hrow p { flex: 1 0 100%; margin: 2px 0 0; }
.none { display: flex; justify-content: space-between; color: inherit; }
</style>
