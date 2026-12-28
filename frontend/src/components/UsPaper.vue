<!-- 美股模擬帳戶：照 QQQ 200 日線規則買賣，和一直抱 QQQ 比。版面和台股模擬帳戶同一個樣子，只有一個規則帳戶 -->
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
        <p v-if="saveMsg" class="small error">{{ saveMsg }}</p>
      </form>
      <div class="top">
        <strong>{{ ymd(rule?.started_on || d.config.start_on) }} 開始・本金 {{ usd(d.config.capital) }}</strong>
        <NButton v-if="!open" size="small" secondary @click="show"><Icon name="settings" />&nbsp;改開始日期或本金</NButton>
      </div>
      <p v-if="!rule">{{ md(d.config.start_on) }} 美股收盤後開始，下一個交易日開盤第一次買賣，之後這裡就有賺賠。</p>
      <template v-else>
        <table class="stbl">
          <thead><tr><th>帳戶</th><th>賺賠</th><th>報酬</th><th>最多跌過</th></tr></thead>
          <tbody><tr v-for="a in rows" :key="a.n" @click="a.r === rule && (look = true)"><td><button v-if="a.r === rule" type="button" class="acct">{{ a.n }}<span aria-hidden="true">&nbsp;›</span></button><template v-else>{{ a.n }}</template></td><td class="num" :class="sign(a.r.return, 2)">{{ signed(a.r.equity - a.r.capital) }}</td>
            <td class="num" :class="sign(a.r.return, 2)">{{ pct(a.r.return, 2) }}</td><td class="num">{{ drop(a.r.mdd) }}</td></tr></tbody>
        </table>
        <p v-if="full.on || rule.curve.length < 2">{{ usPaperLine(rule, hold) }}</p>
      </template>
      <p class="small" :class="d.stale ? 'warn' : 'muted'">{{ md(d.data_date) }} 收盤<template v-if="d.stale">，{{ md(d.expected) }} 的還沒更新到</template></p>
    </div>

    <!-- 跟台股一樣：點「照規則」才從下面滑上來 -->
    <Sheet v-if="rule && look" title="照規則（假錢）" :side="wide ? 'right' : 'bottom'" @close="look = false"><div class="uspaper">
      <h2>{{ md(d.next_session) }} 開盤排好的單</h2>
      <div class="card">
        <p v-if="!rule.order" class="muted none">不用動，{{ rule.position ? "繼續拿著 QQQ" : "繼續放現金" }}。</p>
        <div v-else class="row"><div class="line"><span class="chip" :class="rule.order.side">{{ rule.order.side === "buy" ? "買" : "賣" }}</span><RouterLink to="/us/stock/QQQ" class="sid">QQQ</RouterLink>
          <span class="amt num">{{ rule.order.side === "sell" ? `全部 ${rule.order.shares} 股` : "用全部現金" }}</span></div><div class="why">{{ rule.order.reason }}</div></div>
      </div>

      <template v-if="rule.curve.length > 1">
        <h2>淨值走勢</h2>
        <div class="card"><div class="muted small">藍線：照規則　灰線：一直抱 QQQ</div><LineBars :dates="rule.curve.map((x) => x.date)" :height="200" :series="chart" :tfmt="(v) => usd(v)" /></div>
      </template>

      <h2>持倉 <span class="count">{{ md(rule.date) }} 收盤</span></h2>
      <div class="card">
        <div v-if="rule.position" class="row">
          <div class="line"><RouterLink to="/us/stock/QQQ" class="sid">QQQ</RouterLink><span class="amt num">{{ usd(rule.position.value) }}</span></div>
          <div class="meta"><span>{{ rule.position.shares }} 股・均價 {{ N(rule.position.cost, 2) }}・現價 {{ N(rule.position.close, 2) }}</span>
            <span class="num" :class="sign(rule.position.pnl_pct)">{{ signed(rule.position.pnl) }}（{{ pct(rule.position.pnl_pct) }}）</span></div>
          <div class="meta muted"><span>占 {{ Math.round((rule.position.value / rule.equity) * 100) }}%</span><span>{{ md(rule.position.entry_date) }} 買</span></div>
        </div>
        <div class="row"><div class="line"><span class="sid plain">現金</span><span class="amt num">{{ usd(rule.cash) }}</span></div></div>
      </div>

      <h2>成交紀錄 <span class="count">{{ deals }} 筆・手續費 {{ usd(rule.fees_total) }}<template v-if="rule.dividends_total">・股息 {{ usd(rule.dividends_total) }}</template></span></h2>
      <div class="card">
        <p v-if="!rule.trades.length" class="muted none">還沒有成交。</p>
        <div v-for="(t, i) in rule.trades" :key="i" class="row">
          <div class="line"><span class="chip" :class="t.side">{{ SIDE[t.side] }}</span><span class="sid plain">{{ ymd(t.date) }}</span>
            <span v-if="t.pnl != null" class="amt num" :class="sign(t.pnl)">{{ signed(t.pnl) }}</span></div>
          <div v-if="t.side !== 'dividend'" class="meta"><span>{{ t.shares }} 股 × {{ N(t.price, 2) }} = {{ usd(t.shares * t.price) }}</span><span class="muted">手續費 {{ usd(t.fee) }}</span></div>
          <div class="why">{{ t.reason }}</div>
        </div>
        <p v-for="x in rule.skipped" :key="x.date" class="muted small">{{ md(x.date) }}：{{ x.reason }}</p>
      </div>
    </div></Sheet>

    <!-- Claude 看的（full.js） -->
    <details v-if="full.on" class="card how">
      <summary>模擬怎麼算</summary>
      <ul>
        <li>規則：QQQ 收盤比 200 日線高 1% 以上就持有，低 1% 以上就放現金，中間維持原狀。每天收盤後看，下一個交易日開盤買賣。</li>
        <li>成本：手續費 {{ N(d.costs.fee_rate * 100, 2) }}%、最低 {{ usd(d.costs.fee_min) }}，買貴賣便宜各 {{ N(d.costs.slippage * 100, 2) }}%，股息先扣 {{ N(d.costs.dividend_tax * 100, 0) }}% 稅。兩個帳戶算法一樣。</li>
        <li>只買整股，買完剩的留現金。現金沒算利息，所以規則放現金的時候會少算一點。</li>
        <li>全部用美元算，沒算換匯的成本和匯率漲跌。</li>
        <li>每次都從開始那天重算；QQQ 分割或補到股息時，以前的數字會跟著小改。</li>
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
import { usPaperLine } from "../us.js";

const SIDE = { buy: "買", sell: "賣", dividend: "股息" };
const d = ref(null), loading = ref(true), error = ref(""), look = ref(false), wide = useWide();
const rule = computed(() => d.value?.rule), hold = computed(() => d.value?.hold);
const rows = computed(() => [{ n: "照規則", r: rule.value }, { n: "一直抱 QQQ", r: hold.value }]);
const deals = computed(() => rule.value.trades.filter((t) => t.side !== "dividend").length);
const chart = computed(() => [{ n: "一直抱 QQQ", c: "var(--muted)", v: hold.value.curve.map((x) => x.equity), sw: 1.4 }, { n: "照規則", c: "var(--on)", v: rule.value.curve.map((x) => x.equity), sw: 1.8 }]);
const usd = (x) => (Math.abs(x) >= 1000 ? `US$${N(x, 0)}` : moneyIn(x, "US$")), signed = (x) => signedMoney(x, "US$");
const drop = (x) => (x > -0.00005 ? "沒跌過" : pct(x, 1));
const ymd = (s) => (s ? `${+s.slice(0, 4)}/${md(s)}` : "—");

async function load() {
  loading.value = true; error.value = "";
  try { d.value = await api.get("/us/paper"); } catch (e) { error.value = e.message; } finally { loading.value = false; }
}
onMounted(load);

const open = ref(false), startOn = ref(null), cap = ref(null), capBad = ref(false), saving = ref(false), saveMsg = ref("");
trackEditing(open);
watch(open, () => { capBad.value = false; saveMsg.value = ""; });
const capEnter = selectOnEnter(false);
function show() { startOn.value = d.value.config.start_on; cap.value = d.value.config.capital; open.value = true; }
const badStart = (ts) => { const x = ymdLocal(ts); return x < d.value.config.earliest_start || x > d.value.next_session; };
async function restart() {
  if (!(cap.value > 0)) { saveMsg.value = "請填本金，例如 30,000"; return; }
  saving.value = true; saveMsg.value = "";
  try { await api.put("/us/paper", { capital: cap.value, start_on: startOn.value || null }); open.value = false; await load(); } catch (e) { saveMsg.value = e.message; } finally { saving.value = false; }
}
</script>

<style scoped>
.head h1 { font-size: var(--fs-h1); margin: 4px 4px 2px; }
.head p { margin: 0 4px 12px; }
.status { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
.status p { margin: 0; line-height: 1.5; }
.top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.setup { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; border-bottom: 1px solid var(--line); padding-bottom: 12px; max-width: 760px; }
.setup label { display: grid; gap: 4px; font-size: var(--fs-small); color: var(--muted); }
.setup .setbtns { display: flex; gap: 10px; align-items: end; flex-wrap: wrap; }
.setup p { grid-column: 1 / -1; }
.stbl td:first-child { white-space: normal; }
.acct { border: 0; background: none; padding: 0; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.acct > span { color: var(--muted); }
@media (max-width: 429px) { .stbl th, .stbl td { padding-left: 3px; padding-right: 3px; } }
@media (max-width: 374px) { .stbl th:nth-child(2), .stbl td:nth-child(2) { display: none; } }
.row { padding: 10px 0; border-bottom: 1px solid var(--line); }
.row:first-child { padding-top: 0; }
.row:last-child { border-bottom: 0; padding-bottom: 0; }
.line { display: flex; align-items: center; gap: 8px; }
.sid { font-weight: 600; flex: 1; min-width: 0; }
.sid.plain { color: var(--text); }
.amt { font-weight: 600; }
.meta { display: flex; justify-content: space-between; gap: 8px; font-size: var(--fs-small); margin-top: 4px; }
.why { color: var(--muted); font-size: var(--fs-small); margin-top: 4px; line-height: 1.45; }
.none { margin: 0; }
.chip.dividend { color: var(--on); }
.small { font-size: var(--fs-small); }
.how summary { cursor: pointer; font-weight: 600; }
.how ul { margin: 10px 0 0; padding-left: 20px; color: var(--muted); font-size: var(--fs-small); line-height: 1.6; }
/* 面板（holdings.css）也有 .line、h2，這裡蓋回來 */
.uspaper h2 { margin: 22px 0 8px; }
.uspaper h2:first-child { margin-top: 4px; }
.uspaper .line { min-height: 0; border-top: 0; padding-top: 0; }
</style>
