<!-- 美股模擬帳戶：幾種買大盤的比例、自己配的、照 QQQ 規則，一列一種、走勢畫在同一張圖（使用者 12/31：「分幾個策略 買大盤也可以買幾成幾成」）。
     點一列才滑上來那個帳戶的持股、排好的單和成交，跟台股一樣 -->
<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">讀不到美股模擬帳戶：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="uspaper">
    <header class="head">
      <h1>美股模擬帳戶（假錢）</h1>
    </header>

    <div class="card status">
      <form v-if="open" class="setup" @submit.prevent="restart">
        <label>從哪天開始
          <NDatePicker v-model:formatted-value="startOn" value-format="yyyy-MM-dd" type="date" clearable :input-readonly="true" :is-date-disabled="badStart" placeholder="空白＝下一個交易日" /></label>
        <label v-bind="capEnter">本金
          <NInputNumber v-model:value="cap" :show-button="false" :min="5000" :max="10000000" :format="fmtMoney" :parse="parseMoney" :input-props="{ inputmode: 'numeric', 'aria-label': '本金（美元）' }"
            @blur="(e) => (capBad = Number.isNaN(parseMoney(e.target.value)))"><template #prefix>US$</template></NInputNumber>
          <span v-if="capBad" class="error">看不懂，沒有改</span></label>
        <div class="setbtns"><NButton type="primary" attr-type="submit" :loading="saving">用這個設定重算</NButton><NButton @click="open = false">取消</NButton></div>
        <p class="small">最早可以選 {{ ymd(d.config.earliest_start) }}</p>
      </form>
      <div class="top">
        <strong>{{ ymd(started || d.config.start_on) }} 開始・本金 {{ usd(d.config.capital) }}</strong>
        <NButton v-if="!open" size="small" secondary @click="show"><Icon name="settings" />&nbsp;改開始日期或本金</NButton>
      </div>
      <div class="quick" role="group" aria-label="從哪天開始">
        <button v-for="[n, day] in quick" :key="n" type="button" :aria-pressed="day === d.config.start_on" :disabled="saving" @click="save(d.config.capital, day)">{{ n }}</button>
      </div>
      <p v-if="saveMsg" class="small error">{{ saveMsg }}</p>
      <p v-if="!started">{{ md(d.config.start_on) }} 美股收盤後開始，下一個交易日開盤第一次買賣，之後這裡就有賺賠。</p>

      <table class="stbl">
        <thead><tr><th>帳戶</th><th>賺賠 US$</th><th>報酬</th><th>比 SPY</th><th>從高點<br />最多跌</th></tr></thead>
        <tbody>
          <tr v-for="a in d.accounts" :key="a.id" @click="look = a.id">
            <td><button type="button" class="acct" :class="{ dash: a.id === 'rule' }" :style="{ '--ink': INK[a.id] }"><span><i v-for="x in a.name.split(/(?=＋|200)/)" :key="x">{{ x }}</i><small v-if="a.id === 'own' && a.weights"><i v-for="x in mixText(a.weights).split(/(?<=、)/)" :key="x">{{ x }}</i></small><small v-if="a.id === 'rule' && a.curve">{{ a.positions.length ? "現在拿著 QQQ" : "現在放現金" }}</small></span></button></td>
            <template v-if="a.curve">
              <td class="num" :class="sign(a.return, 3)">{{ signedMoney(a.equity - a.capital, "") }}</td>
              <td class="num" :class="sign(a.return, 1)">{{ big ? grouped(pct(a.return, 0)) : pct(a.return, 1) }}</td>
              <td class="num" :class="a.id !== 'spy' && sign(a.vs, 1)">{{ a.id === "spy" ? "基準" : points(a.vs) }}</td>
              <td class="num">{{ drop(a.mdd) }}</td>
            </template>
            <td v-else-if="a.id === 'own' && !a.weights" colspan="4"><span class="fill">填幾成幾成</span></td>
            <td v-else colspan="4" class="muted">還沒開始</td>
          </tr>
        </tbody>
      </table>
      <LineBars v-if="d.dates.length > 1" :dates="d.dates" :height="wide ? 300 : 230" :series="series" :yfmt="(v) => `${N(v, 0)}%`" :tfmt="(v) => pct(v / 100, 1)" />
      <p class="small" :class="d.stale ? 'warn' : 'muted'">{{ ymd(d.data_date) }} 收盤<template v-if="d.stale">，{{ md(d.expected) }} 的還沒更新到</template></p>
    </div>

    <Sheet v-if="acc" :title="`${acc.name}（假錢）`" :side="wide ? 'right' : 'bottom'" @close="look = ''"><div class="uspaper">
      <form v-if="acc.id === 'own'" class="card mix" @submit.prevent="saveMix">
        <div v-for="s in d.choices" :key="s" class="line">
          <span class="sid plain">{{ s }} {{ WHAT[s] }}</span>
          <button type="button" class="step" :aria-label="`${s} 少一成`" :disabled="!mix[s]" @click="mix[s] -= 1">−</button>
          <output class="num" :aria-label="s">{{ mix[s] }} 成</output>
          <button type="button" class="step" :aria-label="`${s} 多一成`" :disabled="mix[s] >= 10" @click="mix[s] += 1">＋</button>
        </div>
        <div class="line total"><span class="sid plain">加起來</span><b class="num" :class="{ warn: mixLeft(mix) }">{{ total }} 成<template v-if="mixLeft(mix)">，{{ mixLeft(mix) }}</template></b></div>
        <NButton type="primary" attr-type="submit" block :loading="saving" :disabled="!!mixLeft(mix)">用這個比例算</NButton>
        <p v-if="mixMsg" class="small error">{{ mixMsg }}</p>
      </form>

      <template v-if="acc.curve && !changed">
        <template v-if="acc.orders.length && !d.stale">
          <h2>{{ md(d.next_session) }} 開盤排好的單</h2>
          <div class="card">
            <div v-for="(o, i) in acc.orders" :key="i" class="row"><div class="line"><span class="chip" :class="o.side">{{ SIDE[o.side] }}</span><RouterLink :to="`/us/stock/${o.sid}`" class="sid">{{ o.sid }}</RouterLink>
              <span class="amt num">{{ o.shares ? `${o.shares} 股` : "用全部現金" }}</span></div></div>
          </div>
        </template>

        <h2>持倉 <span class="count">{{ md(acc.date) }} 收盤</span></h2>
        <div class="card">
          <div v-for="p in acc.positions" :key="p.sid" class="row">
            <div class="line"><RouterLink :to="`/us/stock/${p.sid}`" class="sid">{{ p.sid }} {{ WHAT[p.sid] }}</RouterLink><span class="amt num">{{ usd(p.value) }}</span></div>
            <div class="meta"><span>{{ p.shares }} 股・占 {{ Math.round((p.value / acc.equity) * 100) }}%</span>
              <span class="num" :class="sign(p.pnl_pct)">{{ signed(p.pnl) }}（{{ pct(p.pnl_pct) }}）</span></div>
          </div>
          <div class="row"><div class="line"><span class="sid plain">現金</span><span class="amt num">{{ usd(acc.cash) }}</span></div></div>
          <p v-for="s in acc.short" :key="s" class="warn small">本金太少，{{ s }} 一股都買不到</p>
        </div>

        <h2>成交紀錄 <span class="count">{{ deals.length }} 筆・手續費 {{ usd(acc.fees_total) }}<template v-if="acc.dividends_total">・股息 {{ usd(acc.dividends_total) }}</template></span></h2>
        <div class="card">
          <p v-if="!deals.length" class="muted none">還沒有成交。</p>
          <div v-for="(t, i) in deals.slice(0, more)" :key="i" class="row">
            <div class="line"><span class="chip" :class="t.side">{{ SIDE[t.side] }}</span><span class="sid plain">{{ t.sid }}</span><span class="num">{{ ymd(t.date) }}</span></div>
            <div class="meta"><span>{{ t.shares }} 股 × {{ N(t.price, 2) }} = {{ usd(t.shares * t.price) }}</span>
              <span v-if="t.pnl != null" class="num" :class="sign(t.pnl)">{{ signed(t.pnl) }}</span></div>
          </div>
          <NButton v-if="deals.length > more" size="small" @click="more = 999">全部 {{ deals.length }} 筆</NButton>
        </div>
      </template>
    </div></Sheet>

    <!-- Claude 看的（full.js） -->
    <details v-if="full.on" class="card how">
      <summary>模擬怎麼算</summary>
      <ul>
        <li>買大盤的：開始那天收盤決定，下一個交易日開盤買。每年第一個交易日看一次，有一檔或現金差 {{ N(d.costs.drift * 100, 0) }} 個百分點以上才調回原本的比例，平常不動。</li>
        <li>QQQ 看 200 日線進出：收盤比 200 日線高 1% 以上就持有，低 1% 以上就放現金，中間維持原狀。每天收盤後看，下一個交易日開盤買賣。</li>
        <li>成本：手續費 {{ N(d.costs.fee_rate * 100, 2) }}%、最低 {{ usd(d.costs.fee_min) }}，買貴賣便宜各 {{ N(d.costs.slippage * 100, 2) }}%，股息先扣 {{ N(d.costs.dividend_tax * 100, 0) }}% 稅，留到隔年第一個交易日一起買。每個帳戶算法一樣。</li>
        <li>只買整股，買完剩的留現金。現金沒算利息。</li>
        <li>全部用美元算，沒算換匯的成本和匯率漲跌。</li>
        <li>每次都從開始那天用真的收盤價重算，2026/12/31 以前的都是事後算的，不是當時記的。</li>
        <li>這裡不會送出任何真的單。</li>
      </ul>
    </details>
  </div>
</template>

<script setup>
import { NButton, NDatePicker, NInputNumber } from "naive-ui";
import { computed, onMounted, ref, watch } from "vue";
import Icon from "./Icon.vue";
import Loading from "./Loading.vue";
import "./holdings/holdings.css";
import Sheet from "./holdings/Sheet.vue";
import LineBars from "./market/LineBars.vue";
import { N, md } from "./market/fmt.js";
import { api, pct, sign } from "../api.js";
import { ymdLocal } from "../dates.js";
import { selectOnEnter, trackEditing } from "../fields.js";
import { fmtMoney, moneyIn, parseMoney, signedMoney } from "../holdings.js";
import { full } from "../full.js";
import { useWide } from "../media.js";
import { mixLeft, mixText, starts } from "../us.js";

const SIDE = { buy: "買", sell: "賣", dividend: "股息" }, WHAT = { VT: "全球", SPY: "美國", QQQ: "科技", SHY: "短債" };
const INK = { vt: "var(--c1)", spy: "var(--c0)", vt_qqq: "var(--c2)", vt_shy: "var(--c3)", own: "var(--c4)", qqq: "var(--c5)", rule: "var(--c6)" };
const d = ref(null), loading = ref(true), error = ref(""), look = ref(""), more = ref(20), wide = useWide();
const acc = computed(() => d.value?.accounts.find((a) => a.id === look.value));
const started = computed(() => d.value.accounts.find((a) => a.started_on)?.started_on);
const deals = computed(() => acc.value.trades.filter((t) => t.side !== "dividend"));
const series = computed(() => d.value.accounts.filter((a) => a.curve).map((a) => ({ n: a.name, c: INK[a.id], v: a.curve.map((x) => x * 100), sw: a.id === "own" ? 2.4 : 1.7, dash: a.id === "rule" ? "4 3" : "" })));
const quick = computed(() => starts(d.value.data_date, d.value.config.earliest_start));
const usd = (x) => (Math.abs(x) >= 1000 ? `US$${N(x, 0)}` : moneyIn(x, "US$")), signed = (x) => signedMoney(x, "US$");
const drop = (x) => (x > -0.0005 ? "沒跌過" : pct(x, 1));
const big = computed(() => d.value.accounts.some((a) => Math.abs(a.return) >= 1)); // 有一個上百，整張表都不寫小數，手機一列才放得下
const grouped = (s) => s.replace(/\d+/, (n) => Number(n).toLocaleString("en-US"));
const points = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${(x * 100).toFixed(big.value ? 0 : 1).replace("-", "−")} 點`);
const ymd = (s) => (s ? `${+s.slice(0, 4)}/${md(s)}` : "—");

async function load() {
  error.value = "";
  try {
    const got = await api.get("/us/paper");
    if (!got.accounts) throw new Error("網站正在換新版，等幾分鐘");
    d.value = got;
  } catch (e) { error.value = e.message; } finally { loading.value = false; }
}
onMounted(load);

const open = ref(false), startOn = ref(null), cap = ref(null), capBad = ref(false), saving = ref(false), saveMsg = ref("");
trackEditing(open);
watch(open, () => { capBad.value = false; saveMsg.value = ""; });
const capEnter = selectOnEnter(false);
function show() { startOn.value = d.value.config.start_on; cap.value = d.value.config.capital; open.value = true; }
const badStart = (ts) => { const x = ymdLocal(ts); return x < d.value.config.earliest_start || x > d.value.next_session; };
async function save(capital, start_on) {
  saving.value = true; saveMsg.value = "";
  try { await api.put("/us/paper", { capital, start_on }); open.value = false; await load(); } catch (e) { saveMsg.value = e.message; } finally { saving.value = false; }
}
function restart() {
  if (!(cap.value > 0)) { saveMsg.value = "請填本金，例如 30,000"; return; }
  save(cap.value, startOn.value || null);
}

// 自己配：以成為單位，加起來剛好 10 成才能按
const mix = ref({}), mixMsg = ref("");
const total = computed(() => Object.values(mix.value).reduce((a, b) => a + b, 0));
const changed = computed(() => acc.value?.id === "own" && d.value.choices.some((s) => (mix.value[s] || 0) * 10 !== (acc.value.weights?.[s] || 0))); // 改到一半：底下上次那份持股先收起來
watch(look, () => {
  more.value = 20; mixMsg.value = "";
  if (acc.value?.id === "own") mix.value = Object.fromEntries(d.value.choices.map((s) => [s, Math.round((acc.value.weights?.[s] || 0) / 10)]));
});
async function saveMix() {
  saving.value = true; mixMsg.value = "";
  try {
    await api.put("/us/paper/mix", { weights: Object.fromEntries(Object.entries(mix.value).map(([s, n]) => [s, n * 10])) });
    await load(); look.value = "";
  } catch (e) { mixMsg.value = e.message; } finally { saving.value = false; }
}
</script>

<style scoped>
/* 圖上每條線的顏色（網站只有深色底）：用色弱模擬驗過分得開 */
.uspaper { --c0: #b6bcc6; --c1: #4a9bf5; --c2: #e76624; --c3: #00a888; --c4: #9887ef; --c5: #e24d8b; --c6: #d28e05; }
.head h1 { font-size: var(--fs-h1); margin: 4px 4px 2px; }
.status { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
.status p { margin: 0; line-height: 1.5; }
.top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.quick { display: flex; gap: 8px; }
.quick button { min-height: 36px; padding: 0 14px; border-radius: 18px; border: 1px solid var(--line); background: none; color: var(--text); font-size: var(--fs-small); cursor: pointer; }
.quick button[aria-pressed="true"] { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 16%, transparent); font-weight: 600; }
.setup { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; border-bottom: 1px solid var(--line); padding-bottom: 12px; max-width: 760px; }
.setup label { display: grid; gap: 4px; font-size: var(--fs-small); color: var(--muted); }
.setup .setbtns { display: flex; gap: 10px; align-items: end; flex-wrap: wrap; }
.setup p { grid-column: 1 / -1; }
.stbl tbody tr { cursor: pointer; }
.stbl th { vertical-align: bottom; line-height: 1.3; }
.stbl td { vertical-align: middle; }
.stbl td:first-child { white-space: normal; }
/* 名稱前面那一小段就是圖上那條線的顏色和虛實，不另外寫圖例 */
.acct { display: flex; align-items: center; gap: 7px; border: 0; background: none; padding: 0; color: inherit; font: inherit; line-height: 1.35; text-align: left; cursor: pointer; }
.acct::before { content: ""; flex: none; width: 14px; height: 3px; border-radius: 2px; background: var(--ink); }
.acct.dash::before { border-radius: 0; background: repeating-linear-gradient(to right, var(--ink) 0 4px, transparent 4px 6px); }
.acct i { display: inline-block; font-style: normal; white-space: nowrap; }
.acct small { display: block; color: var(--muted); font-size: var(--fs-small); }
.fill { color: var(--accent); font-weight: 600; }
@media (max-width: 429px) { .stbl { font-size: var(--fs-small); } .stbl th, .stbl td { padding-left: 2px; padding-right: 2px; } .acct { gap: 5px; } .acct::before { width: 10px; } }
@media (max-width: 374px) { .stbl th:nth-child(2), .stbl td.num:nth-child(2) { display: none; } }
.row { padding: 10px 0; border-bottom: 1px solid var(--line); }
.row:first-child { padding-top: 0; }
.row:last-child { border-bottom: 0; padding-bottom: 0; }
.line { display: flex; align-items: center; gap: 8px; }
.sid { font-weight: 600; flex: 1; min-width: 0; }
.sid.plain { color: var(--text); }
.amt { font-weight: 600; }
.meta { display: flex; justify-content: space-between; gap: 8px; font-size: var(--fs-small); margin-top: 4px; }
.none { margin: 0; }
.small { font-size: var(--fs-small); }
.mix { display: grid; gap: 10px; }
.mix .total { min-height: 32px; }
.mix output { min-width: 3.2em; text-align: center; font-weight: 600; }
.mix button.step.step { flex: none; display: grid; place-items: center; width: 44px; height: 44px; padding: 0; border-radius: 22px; border: 1px solid var(--muted); background: none; color: var(--text); font-size: var(--fs-title); cursor: pointer; }
.mix button.step.step:disabled { opacity: 0.35; cursor: default; }
.how summary { cursor: pointer; font-weight: 600; }
.how ul { margin: 10px 0 0; padding-left: 20px; color: var(--muted); font-size: var(--fs-small); line-height: 1.6; }
/* 面板（holdings.css）也有 .line、h2，這裡蓋回來 */
.uspaper h2 { flex-wrap: wrap; margin: 22px 0 8px; }
.uspaper h2:first-child { margin-top: 4px; }
.uspaper .line { min-height: 0; border-top: 0; padding-top: 0; }
</style>
