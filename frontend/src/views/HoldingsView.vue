<template>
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
    <p v-if="!form.id" class="muted full help">
      買進日期填實際成交的那天；同一檔分兩筆成交（例如整股和零股）就填平均價。手續費不用算進去。
    </p>
    <p class="muted full help">
      個股收盤跌破 20 日線、或跌破停損價，隔天會提醒賣。00631L 在加權跌破 200 日線下 2% 時提醒換成 0050；0050 在加權站回 200 日線上 2% 時提醒換成 00631L。
      美股代號用英文（QQQ、AAPL）：QQQ、QLD、TQQQ 在 QQQ 跌破 200 日線時提醒賣出，其他美股照停損價和 20 日線提醒；新加的美股要等下一次美股更新（台灣時間清晨）才有收盤價。
    </p>
  </form>
  <p v-if="msg" class="muted msg">{{ msg }}<RouterLink v-if="msg === '存好了'" to="/" class="back">回今天</RouterLink></p>

  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }}</div>
  <template v-else>
    <div v-if="!rows.length" class="card muted">還沒有持倉。按「＋ 加入」，系統就會在該賣的時候提醒你。</div>
    <div v-else class="card list">
      <button v-for="h in rows" :key="h.id" class="item" @click="openForm(h)">
        <div class="line1">
          <strong>{{ h.stock_id }}</strong><span class="name">{{ h.name }}</span>
          <span v-if="alertIds.has(h.id)" class="chip sell">該賣</span>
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
    <p v-if="rows.length" class="muted small">點一檔可以修改或刪掉。</p>
  </template>
</template>

<script setup>
import { nextTick, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import { api, getToday, money, pct, price, sign } from "../api.js";
import { todayTaipei } from "../when.js";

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

const ret = (h) => (h.cost && h.close ? h.close / h.cost - 1 : null);

async function load() {
  loading.value = true;
  try { rows.value = await api.get("/holdings"); error.value = ""; } catch (e) { error.value = e.message; }
  loading.value = false;
  try { alertIds.value = new Set(((await getToday(true)).alerts || []).map((a) => a.holding_id)); } catch { /* 略過 */ }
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
onMounted(async () => { prefill(); await load(); });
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
</style>
