<!-- 隔日沖三版每天的結果（使用者 12/31：文字回報「有點不清楚」，要在網站上看）：
     一次看一天，三塊各回答一件事：開盤賣掉賺賠多少、收盤新買哪檔（或不買）、到那天累計多少。勝率、走勢、每一筆在點開的面板裡。 -->
<template>
  <MeTabs />
  <OnlyTw v-if="market.us">隔日沖只有台股</OnlyTw>
  <Loading v-else-if="loading" />
  <div v-else-if="!day && os.some(Boolean)" class="card">隔日沖尚未開始</div>
  <div v-else-if="!day" class="card error">隔日沖載入失敗 <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="paper on">
    <header class="head">
      <h1>隔日沖（模擬）</h1>
      <nav class="day" aria-label="日期">
        <button type="button" aria-label="前一天" :disabled="at <= 0" @click="pick = days[at - 1]">‹</button>
        <b>{{ label(day) }}</b>
        <button type="button" aria-label="後一天" :disabled="at >= days.length - 1" @click="pick = days[at + 1]">›</button>
      </nav>
    </header>
    <p v-if="waiting" class="next" :class="{ warn: waiting.warn }" role="status">{{ waiting.text }}</p>

    <div class="three">
      <div class="card">
        <table class="sell">
          <colgroup><col class="c1" /><col /><col class="c3" /><col class="c3" /><col class="c5" /></colgroup>
          <thead><tr><th colspan="2">開盤賣出</th><th>買進價</th><th>賣出價</th><th>報酬率</th></tr></thead>
          <tbody>
            <tr v-for="{ id, name, s } in rows" :key="id">
              <td>{{ name }}</td>
              <template v-if="s.stock_id">
                <td class="who"><Stock :x="s" /><small v-if="s.note">{{ s.note }}</small></td>
                <td class="num">{{ price(s.buy) }}</td>
                <template v-if="s.kind === 'sold'"><td class="num">{{ price(s.sell) }}</td><td class="num big" :class="sign(s.net, 2)">{{ pct(s.net, 2) }}</td></template>
                <td v-else colspan="2" class="off">{{ s.text }}</td>
              </template>
              <td v-else colspan="4" class="who off">{{ s.text }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <table>
          <thead><tr><th colspan="3">收盤買進</th></tr></thead>
          <tbody>
            <tr v-for="{ id, name, b } in rows" :key="id">
              <td>{{ name }}</td>
              <td class="who" :colspan="b.stock_id ? 1 : 2">
                <Stock v-if="b.stock_id" :x="b" /><b v-else :class="b.kind">{{ b.text }}</b>
                <small v-if="b.why">{{ b.why }}</small>
              </td>
              <td v-if="b.stock_id" class="num" :class="{ off: b.text }">{{ b.text || price(b.buy) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card sum">
        <b>累計報酬率</b>
        <div class="cells">
          <component :is="o ? 'button' : 'div'" v-for="{ id, name, t, o } in rows" :key="id" :type="o ? 'button' : null" class="cell" @click="o && (open = id)">
            <span class="nm" :class="{ dash: id === VOTE }" :style="{ '--ink': INK[id] }">{{ name }}<template v-if="o">&nbsp;›</template></span>
            <span v-if="t.text" class="off">{{ t.text }}</span>
            <span v-else class="num big" :class="sign(t.ret, 2)">{{ pct(t.ret, 2) }}</span>
            <span v-if="t.tag" class="chip tag">{{ t.tag }}</span>
          </component>
          <div v-for="x in bases" :key="x.since" class="cell"><span class="nm" :style="{ '--ink': INK.base }">{{ x.name }}</span><span class="num big" :class="sign(x.ret, 2)">{{ pct(x.ret, 2) }}</span></div>
        </div>
        <!-- 只有三、四天時每天畫一個點（join），不然看不出有幾天 -->
        <LineBars v-if="series.length" :dates="chart.dates" :series="chart.series" :height="side ? 320 : 160" zero :join="chart.dates.length <= 5" :yfmt="axisPct" :tfmt="(v) => pct(v / 100, 2)" />
      </div>
    </div>

    <Sheet v-if="picked" :title="`${picked.name}（模擬）`" :side="wide ? 'right' : 'bottom'" @close="open = ''">
      <OvernightDetail :key="open" :o="picked.o" :row="picked.row" />
    </Sheet>
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, h, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { api, pct, price, sign } from "../api.js";
import Loading from "../components/Loading.vue";
import LineBars from "../components/market/LineBars.vue";
import MeTabs from "../components/MeTabs.vue";
import OnlyTw from "../components/OnlyTw.vue";
import OvernightDetail from "../components/OvernightDetail.vue";
import "../components/holdings/holdings.css";
import Sheet from "../components/holdings/Sheet.vue";
import { market } from "../market.js";
import { useWide } from "../media.js";
import { toLines } from "../paper.js";
import { AI, axisPct, baseRows, boardDays, boardSeries, boughtOn, ID, INK, lastBooked, overnightRow, soldOn, stepDay, tooLate, totalOn, VERSIONS, VOTE, waitingText } from "../overnight.js";

const PATH = { [ID]: "/overnight", [VOTE]: "/overnight-vote", [AI]: "/overnight-ai" };
const wide = useWide(), side = useWide("(min-width: 900px)"), now = Date.now();
const loading = ref(true), got = ref({}), capital = ref(1e6), holidays = ref(null); // 休市日還沒讀到就不說「還沒更新」，免得休市那天亂催
const pick = ref(""), open = ref("");

const list = computed(() => VERSIONS.map(([id, name]) => ({ id, name, o: got.value[id] || null })));
const os = computed(() => list.value.map((x) => x.o));
const days = computed(() => boardDays(os.value));
const last = computed(() => lastBooked(os.value) || days.value.at(-1) || os.value.find(Boolean)?.start_on || "");
// 一打開是最新記好的那天；AI 版中午先決定的今天，按 › 看
const day = computed(() => pick.value || last.value);
const at = computed(() => days.value.indexOf(day.value));
const prev = computed(() => (holidays.value && day.value ? stepDay(day.value, -1, holidays.value) : days.value.filter((d) => d < day.value).at(-1) || ""));
const late = computed(() => !!holidays.value && !!day.value && tooLate(day.value, now, holidays.value));
const upto = computed(() => (day.value < last.value ? day.value : last.value)); // 累計最多算到記好的那天
const rows = computed(() => list.value.map((x) => ({ ...x, s: soldOn(x.o, day.value, prev.value, x.id), b: boughtOn(x.o, day.value, x.id, late.value), t: totalOn(x.o, upto.value) })));
const bases = computed(() => baseRows(rows.value.map((x) => x.t)));
const series = computed(() => boardSeries(list.value, upto.value));
const chart = computed(() => toLines(series.value));
const waiting = computed(() => holidays.value && waitingText(os.value, now, holidays.value));
const picked = computed(() => { const o = open.value && got.value[open.value]; return o ? { o, name: open.value === ID ? "隔日沖原版" : o.name, row: overnightRow(o, capital.value, open.value) } : null; });

const md = (s) => `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`;
const label = (s) => `${md(s)}（${"日一二三四五六"[new Date(`${s}T00:00:00Z`).getUTCDay()]}）`;
const Stock = ({ x }) => [h(RouterLink, { to: `/stock/${x.stock_id}` }, () => x.name || x.stock_id), x.flag ? h("span", { class: "chip flag" }, x.flag) : null];
Stock.props = ["x"];

async function load() {
  loading.value = true;
  const all = await Promise.all(VERSIONS.map(([id]) => api.get(PATH[id]).then((o) => [id, o?.main ? o : null], () => [id, null])));
  got.value = Object.fromEntries(all);
  loading.value = false;
}
onMounted(() => {
  load();
  api.get("/paper").then((d) => { capital.value = d.config?.capital || 1e6; holidays.value = d.calendar?.tw_holidays || []; }).catch(() => {});
});
</script>

<style scoped>
.head.head { display: flex; align-items: center !important; justify-content: space-between; gap: 8px; margin-bottom: 8px; padding: 0 4px; }
.head.head h1 { font-size: var(--fs-h1); margin: 0; white-space: nowrap; }
.day { display: flex; align-items: center; gap: 4px; white-space: nowrap; }
.day button { width: 44px; height: 44px; padding: 0; font-size: var(--fs-h1); line-height: 1; }
.day button:disabled { opacity: 0.3; cursor: default; }
.next { margin: 0 4px 8px; color: var(--muted); font-size: var(--fs-small); }
.next.warn { color: var(--warn); }
.three { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; align-items: start; }
.three .card { margin: 0; padding: 4px 14px; }
table { font-size: var(--fs-body); }
th, td { padding: 11px 4px; vertical-align: top; }
th { font-size: var(--fs-small); }
th:first-child { color: var(--text); font-weight: 600; }
tbody tr:last-child td { border-bottom: 0; }
.sell { table-layout: fixed; }
.c1 { width: 3.8em; } .c3 { width: 3.7em; } .c5 { width: 4.9em; }
td:first-child { width: 3.8em; color: var(--muted); }
.who { text-align: left; white-space: normal; }
/* 股票連結的點按範圍是整列那麼高（44px），字和版面不變 */
.who :deep(a) { position: relative; }
.who :deep(a)::after { content: ""; position: absolute; inset: -12px -4px; }
.who small { display: block; margin-top: 2px; color: var(--muted); font-size: var(--fs-small); line-height: 1.5; }
.who :deep(.flag) { margin-left: 4px; padding: 1px 6px; color: var(--warn); border-color: color-mix(in srgb, var(--warn) 55%, transparent); }
.off, .wait { color: var(--muted); font-weight: 400; }
.missed { color: var(--warn); }
.big { font-weight: 600; }
.sum.sum { padding: 12px 14px; }
.sum > b { font-size: var(--fs-small); padding: 0 4px; }
.cells { white-space: nowrap; display: grid; grid-template-columns: repeat(auto-fit, minmax(72px, 1fr)); gap: 4px; margin-top: 8px; }
.cell { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 4px; border: 0; background: none; font-size: var(--fs-body); text-align: left; }
.cell .nm { color: var(--muted); font-size: var(--fs-small); }
button.cell .nm { color: var(--text); }
/* 名稱前面那一小段就是圖上那條線的顏色和虛實，不另外寫圖例 */
.nm::before { content: ""; display: inline-block; width: 14px; height: 2px; margin-right: 5px; vertical-align: middle; background: var(--ink); }
.nm.dash::before { background: repeating-linear-gradient(to right, var(--ink) 0 3px, transparent 3px 5.5px); }
.cell .off { line-height: 22px; font-size: var(--fs-small); }
.tag { padding: 1px 5px; }
@media (max-width: 374px) { table { font-size: var(--fs-small); } th, td { padding-left: 2px; padding-right: 2px; } .head.head { flex-wrap: wrap; } .cells { grid-template-columns: 1fr 1fr; } }
@media (min-width: 900px) { .head.head { justify-content: flex-start; gap: 20px; } }
/* 電腦版跟其他頁一樣寬：左邊兩張表（不拉寬，名稱和數字才不會離太遠）、右邊走勢圖，跟美股模擬帳戶同一種排法 */
@media (min-width: 900px) { .three { grid-template-columns: minmax(0, 400px) minmax(0, 1fr); grid-template-rows: auto 1fr; } .sum { grid-column: 2; grid-row: 1 / 3; } }
@media (min-width: 1200px) { .three { grid-template-columns: minmax(0, 480px) minmax(0, 1fr); } }
</style>
