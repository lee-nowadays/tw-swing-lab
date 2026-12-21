<template>
  <MeTabs />
  <header class="head">
    <h1>持倉</h1>
    <button v-if="!formOpen" class="primary" @click="openForm()">＋ 加入</button>
  </header>

  <form v-if="formOpen" ref="formEl" class="card grid" @submit.prevent="save">
    <strong class="full">{{ form.id ? `修改 ${form.stock_id}` : "加入持倉" }}</strong>
    <label class="full">股票代號
      <input v-model.trim="form.stock_id" list="stock-list" required placeholder="例如 2330 或 QQQ" @input="search" />
      <datalist id="stock-list"><option v-for="s in found" :key="s.stock_id" :value="s.stock_id">{{ s.name }}</option></datalist>
    </label>
    <label>股數<input v-model.number="form.shares" type="number" inputmode="numeric" min="1" required placeholder="1 張 = 1000" /></label>
    <label>每股成本<input v-model.number="form.cost" type="number" inputmode="decimal" step="0.01" min="0" placeholder="美股填美元" /></label>
    <label>買進日期<input v-model="form.bought_on" type="date" /></label>
    <label>停損價<input v-model.number="form.stop" type="number" inputmode="decimal" step="0.01" min="0" placeholder="可空白" /></label>
    <label class="full">備註<input v-model="form.note" /></label>
    <div class="actions full">
      <button class="primary" type="submit" :disabled="saving">{{ form.id ? "儲存" : "加入" }}</button>
      <button type="button" @click="closeForm">取消</button>
      <button v-if="form.id" type="button" class="danger" @click="remove(form)">刪掉</button>
    </div>
    <div v-if="form.id" class="full sellbox">
      <strong>賣掉一部分或全部</strong>
      <div class="sellrow">
        <label>賣了幾股（1 張＝1,000 股）<input v-model.number="sell.shares" type="number" inputmode="numeric" min="1" :max="form.shares" :placeholder="`最多 ${money(form.shares)}`" /></label>
        <label>成交價<input v-model.number="sell.price" type="number" inputmode="decimal" step="0.01" min="0" placeholder="照券商成交回報填" /></label>
        <label>賣出日期<input v-model="sell.sold_on" type="date" /></label>
      </div>
      <span v-if="swapFrom" class="muted small">{{ form.stock_id }} 正在換檔：在這裡記的賣出也會算進去，賣得的錢「今天要做的事」會叫你拿去買 {{ settings.core_swap.to }}。</span>
      <button type="button" class="primary" :disabled="saving || !(sell.shares > 0) || !(sell.price > 0)" @click="doSell">記下賣出</button>
      <span class="muted small">只賣一部分也可以，剩下的留在持倉。會記下賺賠（扣掉手續費和證交稅）。「刪掉」只在登記錯的時候用，不會記賺賠。</span>
    </div>
    <p v-if="!form.id" class="muted full help">
      買進日期填實際成交的那天；同一檔分兩筆成交（例如整股和零股）就填平均價。手續費不用算進去。
    </p>
    <p class="muted full help">
      個股收盤跌破出場的均線（多半是 20 日線，看當初是哪一種買點）、或跌破停損價，隔天會提醒賣；除息後停損價會跟著往下調。0050 和 00631L 網站不出賣出提醒，也不算要換多少；「今天要做的事」只寫 ETF 換檔規則現在的狀態，不是對你真錢的建議。
      美股代號用英文（QQQ、AAPL）：QQQ、QLD、TQQQ 在 QQQ 跌破 200 日線時提醒賣出，其他美股照停損價和 20 日線提醒；新加的美股要等下一次美股更新（台灣時間清晨）才有收盤價。
    </p>
  </form>
  <p v-if="msg" class="muted msg">{{ msg }}<RouterLink v-if="msg.startsWith('存好了') || msg.startsWith('記好了')" to="/today" class="back">回今天要做的事</RouterLink></p>
  <div v-if="pnlAsk" class="card ask">
    <p>{{ pnlAsk.q }}</p>
    <div class="actions">
      <button class="primary" @click="takePnl(true)">{{ pnlAsk.yes }}</button>
      <button @click="takePnl(false)">不要</button>
    </div>
  </div>

  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }}</div>
  <template v-else>
    <div v-if="!rows.length" class="card muted">還沒有持倉。按「＋ 加入」，系統就會在該賣的時候提醒你。</div>
    <div v-else class="card list">
      <button v-for="h in rows" :key="h.id" class="item" @click="openForm(h)">
        <div class="line1">
          <strong>{{ h.stock_id }}</strong><span class="name">{{ h.name }}</span>
          <span v-if="alertIds.has(h.id)" class="chip sell">該賣</span>
          <span v-else-if="settings.core_swap?.from === h.stock_id && h.market !== 'us'" class="chip sell">換檔中</span>
          <span class="chip">{{ h.market === "us" ? "美股" : "台股" }}</span>
        </div>
        <div class="nums">
          <span class="num">{{ money(h.shares) }} 股</span>
          <span class="num">成本 {{ price(h.cost) }} → {{ price(h.close) }}</span>
          <strong class="num" :class="sign(ret(h))">{{ pct(ret(h)) }}</strong>
        </div>
        <div v-if="h.stop" class="muted small">停損 {{ price(h.stop) }}<template v-if="h.close">（距 {{ pct(h.stop / h.close - 1) }}）</template></div>
      </button>
    </div>
    <p v-if="rows.length" class="muted small">點一檔可以修改、記下賣出或刪掉。</p>

    <template v-if="trades.length">
      <h2>賣出紀錄 <span class="muted small">合計 <span :class="sign(realized)">{{ realized >= 0 ? "賺" : "賠" }} NT${{ money(Math.abs(realized)) }}</span>（台股，已扣費用）</span></h2>
      <div class="card list">
        <div v-for="t in trades" :key="t.id" class="item trade">
          <div class="line1">
            <strong>{{ t.stock_id }}</strong>
            <span class="name muted">{{ t.sold_on }} 賣 {{ money(t.shares) }} 股，{{ price(t.cost) }} → {{ price(t.price) }}</span>
            <strong class="num" :class="sign(t.pnl)">{{ t.pnl == null ? "—" : `${t.pnl >= 0 ? "+" : "−"}${money(Math.abs(t.pnl))}` }}</strong>
          </div>
          <div class="muted small">
            <template v-if="t.fees">手續費和稅約 {{ money(t.fees) }}</template>
            <button class="link" @click="removeTrade(t)">刪掉這筆紀錄</button>
          </div>
        </div>
      </div>
    </template>
  </template>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import { api, getToday, money, pct, price, sign } from "../api.js";
import { todayTaipei } from "../when.js";
import { loadSettings, settings } from "../settings.js";
import { addPnl, recordSale, undoSale } from "../sell.js";

const ETFS = new Set(["0050", "00631L"]);
const route = useRoute();
const router = useRouter();

const rows = ref([]);
const alertIds = ref(new Set());
const loading = ref(true);
const error = ref("");
const saving = ref(false);
const msg = ref("");
const found = ref([]);
const formOpen = ref(false);
const formEl = ref(null);
const empty = () => ({ id: null, stock_id: "", shares: null, cost: null, bought_on: "", stop: null, note: "" });
const form = ref(empty());
const trades = ref([]);
const realized = computed(() => trades.value.filter((t) => t.market !== "us" && t.pnl != null).reduce((a, t) => a + t.pnl, 0));
const sell = ref({ shares: null, price: null, sold_on: "" });
const swapFrom = computed(() => !!(form.value.id && settings.core_swap?.from === form.value.stock_id));
// 記完賣出（或刪掉記錯的）之後，問要不要把賺賠算進本金
const pnlDone = ref(null);
const pnlAsk = computed(() => {
  const x = pnlDone.value;
  if (!x || !x.pnl) return null;
  const key = x.market === "us" ? "capital_us" : "capital";
  const c = Number(settings[key]);
  if (!(c > 0)) return null;
  const d = x.undo ? -x.pnl : x.pnl;
  const unit = x.market === "us" ? "US$" : "NT$";
  const label = x.market === "us" ? "美股本金" : "台股本金";
  return x.undo
    ? { q: `之前有把這筆的賺賠算進${label}的話，要改回來嗎？本金會從 ${unit}${money(c)} 變成 ${unit}${money(Math.round(c + d))}。`, yes: "改回來" }
    : { q: `這筆${x.pnl >= 0 ? "賺" : "賠"} ${unit}${money(Math.abs(x.pnl))}。要算進${label}嗎？算進去：本金從 ${unit}${money(c)} 變成 ${unit}${money(Math.round(c + d))}，網站照你實際有的錢算。不要：本金不變，${x.pnl < 0 ? `之後網站會叫你另外拿 ${unit}${money(Math.abs(x.pnl))} 補回去買` : "多賺的錢網站不會拿去買"}。`, yes: "算進去（建議）" };
});
function takePnl(yes) {
  const x = pnlDone.value;
  if (yes && x) addPnl(x.market, x.undo ? -x.pnl : x.pnl);
  msg.value = yes ? "本金改好了。" : "本金不變。";
  pnlDone.value = null;
}

const ret = (h) => (h.cost && h.close ? h.close / h.cost - 1 : null);

async function load() {
  loading.value = true;
  try { rows.value = await api.get("/holdings"); error.value = ""; } catch (e) { error.value = e.message; }
  try { trades.value = await api.get("/trades"); } catch { trades.value = []; }
  loading.value = false;
  // 0050／00631L 的換檔不看這裡的提醒：照配法要賣多少在「今天」頁算（上面的「換檔中」）
  try { alertIds.value = new Set(((await getToday(true)).alerts || []).filter((a) => !ETFS.has(a.stock_id)).map((a) => a.holding_id)); } catch { /* 略過 */ }
}
let timer;
function search() {
  clearTimeout(timer);
  const q = form.value.stock_id;
  if (!q) return;
  timer = setTimeout(async () => { try { found.value = await api.get(`/stocks?q=${encodeURIComponent(q)}`); } catch { /* 略過 */ } }, 250);
}
async function openForm(h) {
  form.value = h ? { ...empty(), ...h, bought_on: h.bought_on || "" } : empty();
  sell.value = { shares: null, price: null, sold_on: todayTaipei() };
  formOpen.value = true;
  msg.value = "";
  await nextTick();
  formEl.value?.scrollIntoView({ behavior: "smooth", block: "start" });
}
function closeForm() { formOpen.value = false; form.value = empty(); }
async function save() {
  saving.value = true;
  const { id, ...body } = form.value;
  for (const k of ["cost", "stop"]) if (body[k] === "" || body[k] === 0) body[k] = null;
  if (!body.bought_on) body.bought_on = null;
  try {
    if (id) await api.put(`/holdings/${id}`, body); else await api.post("/holdings", body);
    msg.value = "存好了";
    closeForm();
    await load();
  } catch (e) { msg.value = `沒存成功：${e.message}`; }
  saving.value = false;
}
async function doSell() {
  const close = form.value.close;
  if (close && Math.abs(sell.value.price / close - 1) > 0.1 && !confirm(`成交價 ${sell.value.price} 和最近收盤價 ${close} 差了一成以上，確定沒打錯？`)) return;
  saving.value = true;
  try {
    const r = await recordSale({ holdingId: form.value.id, stockId: form.value.stock_id, shares: sell.value.shares,
      price: sell.value.price, soldOn: sell.value.sold_on });
    msg.value = r.text;
    pnlDone.value = { pnl: r.pnl, market: r.market };
    closeForm();
    await load();
  } catch (e) { msg.value = `沒記成功：${e.message}`; }
  saving.value = false;
}
async function removeTrade(t) {
  if (!confirm(`刪掉 ${t.stock_id} ${t.sold_on} 這筆賣出紀錄？賣掉的 ${money(t.shares)} 股會放回持倉。`)) return;
  try {
    const r = await undoSale(t);
    msg.value = r.text;
    pnlDone.value = { pnl: r.pnl, market: r.market, undo: true };
  } catch (e) { msg.value = `沒刪成功：${e.message}`; }
  await load();
}
async function remove(h) {
  if (!confirm(`把 ${h.stock_id} ${h.name || ""}移出持倉？`)) return;
  await api.del(`/holdings/${h.id}`);
  closeForm();
  await load();
}
// 從「今天」的「我買了」過來：表單先填好代號、股數、價格、停損和今天日期，改成實際成交的數字再按加入
function prefill() {
  const q = route.query;
  if (!q.add) return;
  const num = (v) => (v == null || v === "" ? null : Number(v));
  openForm();
  form.value = { ...empty(), stock_id: String(q.add), shares: num(q.shares), cost: num(q.cost), stop: num(q.stop), bought_on: todayTaipei() };
  msg.value = "先幫你填好了。股數、價格和日期改成實際成交的，再按「加入」。";
  router.replace({ query: {} });
}
onMounted(async () => { prefill(); loadSettings(); await load(); });
</script>

<style scoped>
.head { display: flex; align-items: center; justify-content: space-between; padding: 8px 4px 12px; }
.head h1 { font-size: 1.45rem; margin: 0; }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.grid label { display: grid; gap: 4px; font-size: 0.85rem; color: var(--muted); }
.full { grid-column: 1 / -1; }
.actions { display: flex; gap: 10px; align-items: center; }
.danger { margin-left: auto; color: var(--up); }
.help { margin: 0; font-size: 0.8rem; line-height: 1.5; }
.msg { margin: 0 4px 12px; }
.back { margin-left: 10px; }
.list { padding: 0 16px; }
.item { display: block; width: 100%; text-align: left; border: 0; border-radius: 0; background: none; padding: 14px 0;
  border-bottom: 1px solid var(--line); color: var(--text); }
.item:last-child { border-bottom: 0; }
.line1 { display: flex; align-items: center; gap: 8px; min-width: 0; }
.line1 strong { font-size: 1.05rem; }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 1; }
.nums { display: flex; gap: 12px; align-items: baseline; margin-top: 6px; flex-wrap: wrap; font-size: 0.92rem; }
.nums strong { margin-left: auto; font-size: 1.05rem; }
.small { font-size: 0.82rem; margin-top: 4px; }
.sellbox { display: grid; gap: 8px; border-top: 1px solid var(--line); padding-top: 12px; }
.sellrow { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.sellrow label { display: grid; gap: 4px; font-size: 0.82rem; color: var(--muted); }
.trade { cursor: default; }
.check { display: flex; align-items: center; gap: 8px; font-size: 0.88rem; }
.check input { width: auto; }
.ask p { margin: 0 0 10px; line-height: 1.5; }
.link { border: 0; background: none; padding: 0; margin-left: 8px; color: var(--muted); text-decoration: underline; font-size: 0.8rem; }
h2 { font-size: 1.05rem; margin: 20px 4px 8px; }
</style>
