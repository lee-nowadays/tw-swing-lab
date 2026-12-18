<template>
  <h2>你的持倉</h2>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }}</div>
  <template v-else>
    <div v-if="!rows.length" class="card muted">還沒有持倉。在下面加入，系統就會在該賣的時候提醒你。</div>
    <div v-else class="card">
      <table>
        <thead><tr><th>股票</th><th>股數</th><th>成本</th><th>收盤</th><th>損益</th><th>停損</th><th /></tr></thead>
        <tbody>
          <tr v-for="h in rows" :key="h.id">
            <td>{{ h.stock_id }} {{ h.name }}<span v-if="h.market === 'us'" class="us">美</span></td>
            <td>{{ money(h.shares) }}</td>
            <td>{{ price(h.cost) }}</td>
            <td>{{ price(h.close) }}</td>
            <td :class="cls(h)">{{ h.cost && h.close ? pct(h.close / h.cost - 1) : "—" }}</td>
            <td>{{ price(h.stop) }}</td>
            <td><button @click="edit(h)">改</button> <button @click="remove(h)">刪</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  </template>

  <h2>{{ form.id ? "修改" : "加入" }}持倉</h2>
  <form class="card grid" @submit.prevent="save">
    <label>股票代號
      <input v-model.trim="form.stock_id" list="stock-list" required placeholder="例如 2330 或 QQQ" @input="search" />
      <datalist id="stock-list"><option v-for="s in found" :key="s.stock_id" :value="s.stock_id">{{ s.name }}</option></datalist>
    </label>
    <label>股數<input v-model.number="form.shares" type="number" min="1" required placeholder="台股 1 張 = 1000；美股填股數" /></label>
    <label>每股成本（美股填美元）<input v-model.number="form.cost" type="number" step="0.01" min="0" /></label>
    <label>買進日期<input v-model="form.bought_on" type="date" /></label>
    <label>停損價（可空白）<input v-model.number="form.stop" type="number" step="0.01" min="0" /></label>
    <label>備註<input v-model="form.note" /></label>
    <div class="actions">
      <button class="primary" type="submit" :disabled="saving">{{ form.id ? "儲存" : "加入" }}</button>
      <button v-if="form.id" type="button" @click="reset">取消</button>
      <span v-if="msg" class="muted">{{ msg }}</span>
    </div>
  </form>
  <p class="muted">停損價空白時，個股收盤跌破 20 日線會提醒；00631L 在 ETF 新買點轉弱時提醒換成 0050。</p>
  <p class="muted">美股代號用英文（QQQ、AAPL）。QQQ、QLD、TQQQ 在 QQQ 跌破 200 日線時提醒賣出；其他美股照停損價和 20 日線提醒。新加的美股要等下一次美股更新（台灣時間清晨）才有收盤價。</p>
</template>

<script setup>
import { onMounted, ref } from "vue";
import Loading from "../components/Loading.vue";
import { api, money, pct, price } from "../api.js";

const rows = ref([]);
const loading = ref(true);
const error = ref("");
const saving = ref(false);
const msg = ref("");
const found = ref([]);
const empty = () => ({ id: null, stock_id: "", shares: null, cost: null, bought_on: "", stop: null, note: "" });
const form = ref(empty());

const cls = (h) => (h.cost && h.close ? (h.close >= h.cost ? "pos" : "neg") : "");

async function load() {
  loading.value = true;
  try { rows.value = await api.get("/holdings"); error.value = ""; } catch (e) { error.value = e.message; }
  loading.value = false;
}
let timer;
function search() {
  clearTimeout(timer);
  const q = form.value.stock_id;
  if (!q) return;
  timer = setTimeout(async () => { try { found.value = await api.get(`/stocks?q=${encodeURIComponent(q)}`); } catch { /* 略過 */ } }, 250);
}
function reset() { form.value = empty(); }
function edit(h) { form.value = { ...empty(), ...h, bought_on: h.bought_on || "" }; window.scrollTo(0, document.body.scrollHeight); }
async function save() {
  saving.value = true;
  const { id, ...body } = form.value;
  for (const k of ["cost", "stop"]) if (body[k] === "" || body[k] === 0) body[k] = null;
  if (!body.bought_on) body.bought_on = null;
  try {
    if (id) await api.put(`/holdings/${id}`, body); else await api.post("/holdings", body);
    msg.value = "存好了";
    reset();
    await load();
  } catch (e) { msg.value = `沒存成功：${e.message}`; }
  saving.value = false;
}
async function remove(h) {
  if (!confirm(`刪掉 ${h.stock_id} ${h.name || ""}？`)) return;
  await api.del(`/holdings/${h.id}`);
  await load();
}
onMounted(load);
</script>

<style scoped>
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.grid label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
.actions { grid-column: 1 / -1; display: flex; gap: 10px; align-items: center; }
td button { padding: 2px 8px; font-size: 0.85rem; }
.card { overflow-x: auto; }
.us { margin-left: 6px; font-size: 0.75rem; color: var(--muted); border: 1px solid var(--line); border-radius: 999px; padding: 0 6px; }
</style>
