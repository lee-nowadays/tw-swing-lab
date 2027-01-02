<!-- 美股模擬帳戶：幾種買大盤的比例、照 QQQ 規則，一列一種、走勢畫在同一張圖（使用者 12/31：「分幾個策略 買大盤也可以買幾成幾成」）。
     點一列才滑上來那個帳戶的持股、排好的單和成交，跟台股一樣 -->
<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">美股模擬帳戶載入失敗：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="uspaper">
    <header class="head">
      <h1>美股模擬帳戶</h1>
    </header>

    <div class="card status">
      <form v-if="open" class="setup" @submit.prevent="restart">
        <label>開始日期
          <NDatePicker v-model:formatted-value="startOn" value-format="yyyy-MM-dd" type="date" clearable :input-readonly="true" :is-date-disabled="badStart" placeholder="預設為下一個交易日" /></label>
        <label v-bind="capEnter">本金
          <NInputNumber v-model:value="cap" :show-button="false" :min="5000" :max="10000000" :format="fmtMoney" :parse="parseMoney" :input-props="{ inputmode: 'numeric', 'aria-label': '本金（美元）' }"
            @blur="(e) => (capBad = Number.isNaN(parseMoney(e.target.value)))"><template #prefix>US$</template></NInputNumber>
          <span v-if="capBad" class="error">格式錯誤，未修改</span></label>
        <div class="setbtns"><NButton type="primary" attr-type="submit" :loading="saving">重新計算</NButton><NButton @click="open = false">取消</NButton></div>
        <p class="small">最早可選 {{ ymd(d.config.earliest_start) }}</p>
      </form>
      <div v-if="!open" class="top">
        <strong>{{ ymd(started || d.config.start_on) }} 開始・本金 {{ usd(d.config.capital) }}</strong>
        <NButton quaternary circle aria-label="修改開始日期或本金" @click="show"><template #icon><Icon name="settings" /></template></NButton>
      </div>
      <div v-if="!open" class="quick" role="group" aria-label="期間">
        <button v-for="x in d.spans" :key="x.id" type="button" :aria-pressed="x.id === span" @click="choose(x.id)">{{ x.name }}</button>
      </div>
      <p v-if="saveMsg" class="small error" role="alert">{{ saveMsg }}</p>
      <p v-if="!started">{{ md(d.config.start_on) }} 美股收盤後開始，下一個交易日開盤第一次買賣，之後才會有損益。</p>

      <div class="cmp" :class="{ busy }" :aria-busy="busy">
        <LineBars class="all" v-if="d.dates.length > 1" pick :log="big" :dates="d.dates" :height="wide ? 440 : 250" :series="series(d.accounts, lit)" :yfmt="(v) => `${N(v, 0)}%`" :tfmt="(v) => pct(v / 100, 1)" />
        <table class="stbl">
          <thead><tr><th>帳戶</th><th>損益 US$</th><th>{{ long ? "年化報酬" : "報酬率" }}</th><th>最大<br />跌幅</th></tr></thead>
          <tbody>
            <tr v-for="a in rows" :key="a.id" :class="{ rule: a.id === 'rule' }" @click="a.curve && (look = a.id)">
              <td><button type="button" class="acct" :class="{ dash: a.id === 'rule' }" :style="{ '--ink': INK[a.id] }" :disabled="!a.curve"><span><i v-for="x in a.name.split(/(?=＋)/)" :key="x">{{ x.replace("200 日", "200\u00a0日") }}</i><small v-if="a.id === 'rule' && a.curve">{{ a.positions.length ? "目前持有 QQQ" : "目前持有現金" }}</small><small v-if="a.id === 'qqq'" class="past">2000 年起最多跌 83%</small><b v-if="a.id === calm" class="chip buy">跌幅最小</b></span></button></td>
              <template v-if="a.curve">
                <td class="num" :class="sign(a.return, 3)">{{ signedMoney(a.equity - a.capital, "") }}</td>
                <td class="num" :class="sign(a.annual ?? a.return, 1)">{{ pct(a.annual ?? a.return, 1) }}</td>
                <td class="num" :class="{ calm: a.id === calm }">{{ drop(a.mdd) }}</td>
              </template>
              <td v-else colspan="3" class="muted">尚未開始</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="small" :class="d.stale ? 'warn' : 'muted'">{{ ymd(d.data_date) }} 收盤<template v-if="d.stale">，{{ md(d.expected) }} 尚未更新</template></p>
    </div>

    <Sheet v-if="acc?.curve" :title="`${acc.name}（模擬）`" :side="wide ? 'right' : 'bottom'" @close="look = ''"><div class="uspaper">
      <div v-if="acc.id !== 'spy'" class="versus"><span v-for="a in pair" :key="a.id" class="acct" :class="{ dash: a.id === 'rule' }" :style="{ '--ink': INK[a.id] }">{{ a.name }}</span></div>
      <LineBars v-if="d.dates.length > 1" :log="over(pair)" :dates="d.dates" :height="200" :series="series(pair)" :yfmt="(v) => `${N(v, 0)}%`" :tfmt="(v) => pct(v / 100, 1)" />
      <template v-if="acc.orders.length && !d.stale">
        <h2>{{ md(d.next_session) }} 開盤預計買賣（模擬）</h2>
        <div class="card">
          <div v-for="(o, i) in acc.orders" :key="i" class="row"><div class="line"><span class="chip" :class="o.side">{{ SIDE[o.side] }}</span><RouterLink v-if="PAGE.has(o.sid)" :to="`/us/stock/${o.sid}`" class="sid">{{ o.sid }}</RouterLink><span v-else class="sid plain">{{ o.sid }}</span>
            <span class="amt num">{{ o.shares ? `${N(o.shares, 0)} 股` : "投入全部現金" }}</span></div></div>
        </div>
      </template>

      <h2>持股 <span class="count">{{ md(acc.date) }} 收盤</span></h2>
      <div class="card">
        <div v-for="p in acc.positions" :key="p.sid" class="row">
          <div class="line"><RouterLink v-if="PAGE.has(p.sid)" :to="`/us/stock/${p.sid}`" class="sid">{{ WHAT[p.sid] }} {{ p.sid }}</RouterLink><span v-else class="sid plain">{{ WHAT[p.sid] }} {{ p.sid }}</span><span class="amt num">{{ usd(p.value) }}</span></div>
          <div class="meta"><span class="dots"><span class="keep">{{ N(p.shares, 0) }} 股</span><span class="keep">占比 {{ Math.round((p.value / acc.equity) * 100) }}%</span></span>
            <span class="num" :class="sign(p.pnl_pct)">{{ signed(p.pnl) }}（{{ pct(p.pnl_pct) }}）</span></div>
        </div>
        <div class="row"><div class="line"><span class="sid plain">現金</span><span class="amt num">{{ usd(acc.cash) }}</span></div></div>
        <p v-for="s in acc.short" :key="s" class="warn small">本金不夠買 1 股 {{ s }}</p>
      </div>

      <h2>交易紀錄 <span class="count">{{ deals.length }} 筆・手續費 {{ usd(acc.fees_total) }}<template v-if="acc.dividends_total">・配息 {{ usd(acc.dividends_total) }}</template></span></h2>
      <div class="card">
        <p v-if="!deals.length" class="muted none">尚無交易紀錄</p>
        <div v-for="(t, i) in deals.slice(0, more)" :key="i" class="row">
          <div class="line"><span class="chip" :class="t.side">{{ SIDE[t.side] }}</span><span class="sid plain">{{ t.sid }}</span><span class="num">{{ ymd(t.date) }}</span></div>
          <div class="meta"><span>{{ N(t.shares, 0) }} 股 × {{ N(t.price, 2) }} = {{ usd(t.shares * t.price) }}</span>
            <span v-if="t.pnl != null" class="num" :class="sign(t.pnl)">{{ signed(t.pnl) }}</span></div>
        </div>
        <NButton v-if="deals.length > more" size="small" @click="more = 999">查看全部 {{ deals.length }} 筆</NButton>
      </div>
    </div></Sheet>

    <!-- Claude 看的（full.js） -->
    <details v-if="full.on" class="card how">
      <summary>計算方式</summary>
      <ul>
        <li>長期持有的帳戶：開始日收盤後決定，下一個交易日開盤買進。每年第一個交易日檢查一次，有一檔或現金的占比差到 {{ N(d.costs.drift * 100, 0) }} 個百分點以上才再平衡，其他時間不動。</li>
        <li>QQQ 200 日線策略：收盤價高於 200 日線 1% 以上持有 QQQ，低於 1% 以上持有現金，中間維持原狀。每天收盤後判斷，下一個交易日開盤買賣。</li>
        <li>成本：手續費 {{ N(d.costs.fee_rate * 100, 2) }}%、最低 {{ usd(d.costs.fee_min) }}，買進、賣出滑價各 {{ N(d.costs.slippage * 100, 2) }}%，配息預扣 {{ N(d.costs.dividend_tax * 100, 0) }}% 稅款，隔年第一個交易日再投入。每個帳戶的算法都一樣。</li>
        <li>只買整股，剩下的錢放現金，現金不算利息。</li>
        <li>用美元計算，沒有算換匯成本和匯率變動。</li>
        <li>每次都從開始日用實際股價重新計算；2026/12/31 以前是事後補算，不是當時的紀錄。</li>
        <li>年化報酬率：把整段期間的報酬率換算成每年，滿兩年才計算。報酬率超過 100% 時，走勢圖改用對數刻度。</li>
        <li>QQQ 的 83%：2000/1 到 2021/12 的最大跌幅（含息）；那時 VT 和 VIG 還沒上市，所以表格從 2008 年開始。</li>
        <li>模擬帳戶不會真的下單。</li>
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
import { byDrop, calmest } from "../us.js";

const SIDE = { buy: "買進", sell: "賣出", dividend: "配息" }, WHAT = { VT: "全球股市", SPY: "美股大盤", QQQ: "那斯達克 100", VIG: "股息成長" };
const PAGE = new Set(["VT", "SPY", "QQQ"]); // 有個股頁的才連過去
const INK = { vt: "var(--c1)", spy: "var(--c0)", qqq: "var(--c5)", vig: "var(--c8)", vt_qqq: "var(--c2)", spy_qqq: "var(--c3)", spy_qqq_half: "var(--c7)", vig_qqq: "var(--c4)", rule: "var(--c6)" };
const d = ref(null), loading = ref(true), error = ref(""), look = ref(""), more = ref(3), wide = useWide();
const acc = computed(() => d.value?.accounts.find((a) => a.id === look.value));
const started = computed(() => d.value.accounts.find((a) => a.started_on)?.started_on);
const deals = computed(() => acc.value.trades.filter((t) => t.side !== "dividend"));
const series = (list, lit) => list.filter((a) => a.curve).map((a) => ({ n: a.name, c: INK[a.id], v: a.curve.map((x) => x * 100), sw: 1.8, dash: a.id === "rule" ? "4 3" : "", base: a.id === "spy", dim: lit && !lit.has(a.id) }));
// 九條一起亮看不清楚：平常只亮 SPY、跌最少的、賺最多的，點到哪條亮哪條
const lit = computed(() => new Set(["spy", calm.value, rows.value.filter((a) => a.curve && a.id !== "rule").sort((a, b) => b.return - a.return)[0]?.id]));
const pair = computed(() => d.value.accounts.filter((a) => a.id === "spy" || a.id === look.value));
const rows = computed(() => byDrop(d.value.accounts));
const calm = computed(() => calmest(d.value.accounts, d.value.data_date));
const usd = (x) => (Math.abs(x) >= 1000 ? `US$${N(x, 0)}` : moneyIn(x, "US$")), signed = (x) => signedMoney(x, "US$");
const drop = (x) => (x > -0.0005 ? "0.0%" : pct(x, 1));
const long = computed(() => d.value.accounts.some((a) => a.annual != null));
const over = (list) => list.some((a) => a.curve?.some((x) => x >= 1)), big = computed(() => over(d.value.accounts)); // 有賺超過一倍的：圖用倍數刻度
const ymd = (s) => (s ? `${+s.slice(0, 4)}/${md(s)}` : "—");

// 看哪一段只記在這台裝置，不改存著的開始日；"set"＝自己填的那天
const span = ref("all"), busy = ref(false), saveMsg = ref("");
try { span.value = localStorage.getItem("us-span") || "all"; } catch { /* 不給存就每次從頭 */ }
let asked = 0, shown = ""; // shown＝畫面上的數字是哪一段
async function load() {
  const mine = ++asked, want = span.value;
  if (!d.value) loading.value = true;
  error.value = saveMsg.value = ""; busy.value = true;
  try {
    const got = await api.get(`/us/paper?span=${want}`);
    if (!got.spans) throw new Error("網站更新中，請稍後再試");
    if (mine !== asked) return; // 連按兩顆：只留最後那顆的
    d.value = got; shown = want;
    try { localStorage.setItem("us-span", want); } catch { /* 同上 */ }
  } catch (e) {
    if (mine !== asked) return;
    if (d.value) { saveMsg.value = e.message; span.value = shown; } else error.value = e.message;
  } finally { if (mine === asked) loading.value = busy.value = false; }
}
function choose(id) { span.value = id; return load(); }
onMounted(load);

const open = ref(false), startOn = ref(null), cap = ref(null), capBad = ref(false), saving = ref(false);
trackEditing(open);
watch(open, () => { capBad.value = false; saveMsg.value = ""; });
const capEnter = selectOnEnter(false);
let filled = "";
function show() { startOn.value = filled = d.value.config.start_on; cap.value = d.value.config.capital; open.value = true; }
const badStart = (ts) => { const x = ymdLocal(ts); return x < d.value.config.earliest_start || x > d.value.next_session; };
async function save(capital, start_on) {
  saving.value = true; saveMsg.value = "";
  try { await api.put("/us/paper", { capital, start_on }); open.value = false; await choose(start_on === "same" ? span.value : "set"); } catch (e) { saveMsg.value = e.message; } finally { saving.value = false; }
}
function restart() {
  if (!(cap.value > 0)) { saveMsg.value = "請輸入本金，例如 30,000"; return; }
  save(cap.value, startOn.value === filled ? "same" : startOn.value || null); // 沒動日期就只改本金
}
watch(look, () => { more.value = 3; });
</script>

<style scoped>
/* 圖上每條線的顏色（網站只有深色底）。九條光靠顏色分不開，所以點圖只亮一條，點一列看它和 SPY 兩條 */
.uspaper { --c0: #b6bcc6; --c1: #4a9bf5; --c2: #e76624; --c3: #40e6e6; --c4: #5fd83a; --c5: #e24d8b; --c6: #d28e05; --c7: #a56bff; --c8: #f4ee5a; }
.head h1 { font-size: var(--fs-h1); margin: 4px 4px 10px; }
.status { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
.status p { margin: 0; line-height: 1.5; }
.top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.quick { display: flex; flex-wrap: wrap; gap: 8px; }
.quick button { min-height: 36px; padding: 0 14px; border-radius: 18px; border: 1px solid var(--line); background: none; color: var(--text); font-size: var(--fs-small); cursor: pointer; white-space: nowrap; }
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
.calm { font-weight: 700; }
.acct .past { color: var(--text); }
.cmp { display: grid; gap: 14px; transition: opacity 0.15s; }
.cmp.busy { opacity: 0.45; }
.stbl .rule td { border-top: 2px solid var(--muted); }
.acct:disabled { cursor: default; }
.versus { display: flex; flex-wrap: wrap; gap: 4px 16px; margin-bottom: 6px; }
@media (min-width: 1200px) { .cmp { grid-template-columns: minmax(0, 480px) minmax(0, 1fr); gap: 28px; align-items: start; } .cmp .all { order: 2; } }
.acct .chip { padding: 3px 7px; }
@media (max-width: 429px) { .acct .chip { display: block; width: fit-content; margin-top: 3px; } }
@media (min-width: 430px) { .acct i + .chip { margin-left: 8px; } }
.acct i { display: inline-block; font-style: normal; word-break: keep-all; }
.acct small { display: block; color: var(--muted); font-size: var(--fs-small); }
@media (max-width: 429px) { .stbl { font-size: var(--fs-small); } .stbl th, .stbl td { padding-left: 2px; padding-right: 2px; } .acct { gap: 5px; } .acct::before { width: 10px; } }
@media (max-width: 374px) { .quick { gap: 6px; } .quick button { padding: 0 9px; } .stbl th:nth-child(2), .stbl td.num:nth-child(2) { display: none; } }
.row { padding: 10px 0; border-bottom: 1px solid var(--line); }
.row:first-child { padding-top: 0; }
.row:last-child { border-bottom: 0; padding-bottom: 0; }
.line { display: flex; align-items: center; gap: 8px; }
.sid { font-weight: 600; flex: 1; min-width: 0; }
.sid.plain { color: var(--text); }
.uspaper .line .sid { line-height: 44px; }
.amt { font-weight: 600; }
.meta { display: flex; justify-content: space-between; gap: 8px; font-size: var(--fs-small); margin-top: 4px; }
.none { margin: 0; }
.small { font-size: var(--fs-small); }
.how summary { cursor: pointer; font-weight: 600; }
.how ul { margin: 10px 0 0; padding-left: 20px; color: var(--muted); font-size: var(--fs-small); line-height: 1.6; }
/* 面板（holdings.css）也有 .line、h2，這裡蓋回來 */
.uspaper h2 { flex-wrap: wrap; margin: 22px 0 8px; }
.uspaper h2:first-child { margin-top: 4px; }
.uspaper .line { min-height: 0; border-top: 0; padding-top: 0; }
</style>
