<template>
  <MeTabs />
  <header class="head">
    <h1>持倉</h1>
    <div v-if="!addOpen && !bulkOpen" class="headbtns">
      <NButton @click="bulkOpen = true">一次貼上全部</NButton>
      <NButton type="primary" @click="openAdd()">＋ 加入一檔</NButton>
    </div>
  </header>

  <!-- 一次貼上全部（使用者 12/22：想一次輸入全部的成本） -->
  <div v-if="bulkOpen" class="card bulk">
    <strong>一次貼上全部持倉</strong>
    <p class="muted small">一行一檔：代號、股數、每股成本，用空白隔開。股數可以寫 1350、2張 或 1張350股，成本可以空白。</p>
    <NInput v-model:value="bulkText" type="textarea" :autosize="{ minRows: 5, maxRows: 14 }" :placeholder="BULK_EXAMPLE" />
    <NTable v-if="bulkRows.length" size="small" :single-line="false" class="bulkprev">
      <thead><tr><th>代號</th><th>股數</th><th>成本</th><th></th></tr></thead>
      <tbody>
        <tr v-for="(r, i) in bulkRows" :key="i" :class="{ bad: r.error }">
          <td>{{ r.stock_id }}</td>
          <td>{{ r.shares ? sharesText(r.shares) : "—" }}</td>
          <td>{{ r.cost == null ? "空白" : price(r.cost) }}</td>
          <td class="small">{{ r.error || bulkNote(r) }}</td>
        </tr>
      </tbody>
    </NTable>
    <div class="actions">
      <NButton type="primary" :loading="saving" :disabled="!bulkGood.length || bulkBad.length > 0" @click="saveBulk">
        存起來（{{ bulkGood.length }} 檔）</NButton>
      <NButton @click="bulkOpen = false; bulkText = ''">取消</NButton>
      <span v-if="bulkBad.length" class="muted small">有 {{ bulkBad.length }} 行要先處理，改好才能存</span>
    </div>
  </div>

  <!-- 加入一檔：代號、日期、股數、每股成本就好（使用者 12/22：不要那麼大的表單） -->
  <div v-if="addOpen" class="card addcard">
    <strong>加入一檔</strong>
    <StockPicker v-model="add.stock_id" required @pick="picked = $event" />
    <span v-if="pickedLine" class="hint">{{ pickedLine }}</span>
    <div class="addgrid">
      <NDatePicker v-model:formatted-value="add.bought_on" value-format="yyyy-MM-dd" type="date" :is-date-disabled="future" :input-readonly="true" />
      <NInputNumber v-model:value="add.shares" :show-button="false" :min="1" :precision="0" placeholder="股數，例如 17280"
        :input-props="{ inputmode: 'numeric', 'aria-label': '股數' }"><template #suffix>股</template></NInputNumber>
      <NInputNumber v-model:value="add.cost" :show-button="false" :min="0" placeholder="每股成本（可空白）"
        :input-props="{ inputmode: 'decimal', 'aria-label': '每股成本' }"><template #suffix>{{ addUs ? "美元" : "元" }}</template></NInputNumber>
    </div>
    <p v-if="addSum" class="sum">{{ addSum }}</p>
    <div class="actions">
      <NButton type="primary" :loading="saving" @click="saveAdd">加入</NButton>
      <NButton @click="addOpen = false">取消</NButton>
    </div>
  </div>

  <p v-if="msg" class="muted msg">{{ msg }}</p>
  <div v-if="pnlAsk" class="card ask">
    <p>{{ pnlAsk.q }}</p>
    <div class="actions">
      <NButton type="primary" @click="takePnl(true)">{{ pnlAsk.yes }}</NButton>
      <NButton @click="takePnl(false)">不要</NButton>
    </div>
  </div>

  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }}</div>
  <template v-else>
    <div v-if="!rows.length" class="card muted">還沒有持倉。按「一次貼上全部」或「＋ 加入一檔」照券商庫存登記。</div>
    <!-- 加總：一張卡，台股是主角，美股一行（設計審查 3） -->
    <div v-if="rows.length" class="card total">
      <template v-for="(t, i) in totalCards" :key="t.market">
        <template v-if="i === 0">
          <div class="muted">{{ t.market === "us" ? "美股（美元）" : "台股" }}・{{ t.n }} 檔<template v-if="t.missing.length">（{{ t.missing.join("、") }} 缺價未計）</template>・成本 {{ moneyIn(t.costAmt, t.unit) }}</div>
          <div class="money-big"><span class="cur">{{ t.unit }}</span>{{ money(t.value) }}</div>
          <div><span class="pill" :class="sign(t.ret)">{{ signedMoney(t.pnl, "") }} · {{ pct(t.ret) }}</span></div>
        </template>
        <div v-else class="second">
          <span class="muted">{{ t.market === "us" ? "美股" : "台股" }}・{{ t.n }} 檔</span>
          <strong class="num">{{ moneyIn(t.value, t.unit) }}</strong>
          <span class="pill" :class="sign(t.ret)">{{ signedMoney(t.pnl, "") }} · {{ pct(t.ret) }}</span>
        </div>
      </template>
    </div>
    <!-- 每一檔：點一下往下展開明細 -->
    <div v-if="rows.length" class="card list">
      <div v-for="h in rows" :key="h.id" class="item" :class="{ open: openId === h.id }">
        <button class="head1" :aria-expanded="openId === h.id" @click="openId = openId === h.id ? null : h.id">
          <span class="l">
            <span class="id"><strong>{{ h.stock_id }}</strong> <span class="name">{{ h.name }}</span></span>
            <span class="muted sub num"><span class="nw">{{ sharesText(h.shares) }}</span> · <span class="nw">均價 {{ price(h.cost) }}</span> · <span class="nw">現價 {{ price(h.close) }}</span></span>
          </span>
          <span class="r">
            <strong class="num val">{{ amt(h).value == null ? "—" : moneyIn(amt(h).value, unitOf(h)) }}</strong>
            <span v-if="amt(h).pnl != null" class="num pl" :class="sign(amt(h).ret)">{{ signedMoney(amt(h).pnl, "") }} · {{ pct(amt(h).ret) }}</span>
          </span>
          <span class="chev" aria-hidden="true">{{ openId === h.id ? "▴" : "▾" }}</span>
          <span v-if="missingReason(h)" class="muted small miss">{{ missingReason(h) }}</span>
        </button>
        <HoldingLedger v-if="openId === h.id" :holding="h" @changed="load" @sold="onSold" @removed="onRemoved" />
      </div>
    </div>
    <p v-if="rows.length" class="muted small tip">點一檔看明細、改成本、記下賣出。現價是 {{ closeDates }} 收盤；賺賠已扣掉賣出的手續費（{{ discountText }}）和證交稅的估計。</p>

    <template v-if="trades.length">
      <h2>賣出紀錄 <span class="muted small">合計 <span :class="sign(realized)">{{ realized >= 0 ? "賺" : "賠" }} NT${{ money(Math.abs(realized)) }}</span>（台股，已扣費用）</span></h2>
      <div class="card list">
        <div v-for="t in trades" :key="t.id" class="item trade">
          <div class="line1">
            <strong>{{ t.stock_id }}</strong>
            <span class="name muted">{{ shortDay(t.sold_on) }} 賣 {{ money(t.shares) }} 股，{{ price(t.cost) }} → {{ price(t.price) }}</span>
            <strong class="num" :class="sign(t.pnl)">{{ t.pnl == null ? "—" : `${t.pnl >= 0 ? "+" : "−"}${money(Math.abs(t.pnl))}` }}</strong>
          </div>
          <div class="muted small">
            <template v-if="t.fees">手續費和稅約 {{ money(t.fees) }}</template>
            <NButton text size="small" @click="removeTrade(t)">刪掉這筆紀錄</NButton>
          </div>
        </div>
      </div>
    </template>
  </template>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import HoldingLedger from "../components/HoldingLedger.vue";
import StockPicker from "../components/StockPicker.vue";
import { NButton, NDatePicker, NInput, NInputNumber, NTable, useDialog } from "naive-ui";
import { ask } from "../ask.js";
import { api, money, pct, price, sign } from "../api.js";
import { todayTaipei } from "../when.js";
import { shortDay, ymdLocal } from "../dates.js";
import { loadSettings, settings } from "../settings.js";
import { addPnl, undoSale } from "../sell.js";
import { parseBulk } from "../bulk.js";
import { amounts, isUs, missingReason, moneyIn, sharesText, signedMoney, totals } from "../holdings.js";

const route = useRoute();
const router = useRouter();
const dialog = useDialog();

const rows = ref([]);
const loading = ref(true);
const error = ref("");
const saving = ref(false);
const msg = ref("");
const openId = ref(null);
const trades = ref([]);
const realized = computed(() => trades.value.filter((t) => t.market !== "us" && t.pnl != null).reduce((a, t) => a + t.pnl, 0));
const future = (ts) => ymdLocal(ts) > todayTaipei();

async function load() {
  try { rows.value = await api.get("/holdings"); error.value = ""; } catch (e) { error.value = e.message; }
  try { trades.value = await api.get("/trades"); } catch { trades.value = []; }
  loading.value = false;
}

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
    : { q: `這筆${x.pnl >= 0 ? "賺" : "賠"} ${unit}${money(Math.abs(x.pnl))}。要算進${label}嗎？本金從 ${unit}${money(c)} 變成 ${unit}${money(Math.round(c + d))}。`, yes: "算進去" };
});
function takePnl(yes) {
  const x = pnlDone.value;
  if (yes && x) addPnl(x.market, x.undo ? -x.pnl : x.pnl);
  msg.value = yes ? "本金改好了。" : "本金不變。";
  pnlDone.value = null;
}
async function onSold(r) { msg.value = r.text; pnlDone.value = { pnl: r.pnl, market: r.market }; if (!r.left) openId.value = null; await load(); }
async function onRemoved() { openId.value = null; msg.value = "移出了。"; await load(); }
async function removeTrade(t) {
  if (!(await ask(dialog, `刪掉 ${t.stock_id} ${shortDay(t.sold_on)} 這筆賣出紀錄？賣掉的 ${money(t.shares)} 股會放回持倉。`, { yes: "刪掉", danger: true }))) return;
  try {
    const r = await undoSale(t);
    msg.value = r.text;
    pnlDone.value = { pnl: r.pnl, market: r.market, undo: true };
  } catch (e) { msg.value = `沒刪成功：${e.message}`; }
  await load();
}

const discountText = computed(() => `${Math.round((settings.fee_discount || 1) * 100) / 10} 折`);
const amt = (h) => amounts(h, settings.fee_discount);
const unitOf = (h) => (h.market === "us" || isUs(h.stock_id) ? "US$" : "NT$");
const totalCards = computed(() => {
  const t = totals(rows.value, settings.fee_discount);
  return ["tw", "us"].filter((m) => t[m]).map((m) => ({ ...t[m], unit: m === "us" ? "US$" : "NT$" }));
});
const closeDates = computed(() => [...new Set(rows.value.map((h) => h.close_date).filter(Boolean).map(String))].sort().map((d) => shortDay(d)).join("、") || "最近一天");

// 加入一檔
const addOpen = ref(false);
const picked = ref(null);
const add = ref({ stock_id: "", bought_on: todayTaipei(), shares: null, cost: null });
const addUs = computed(() => isUs(add.value.stock_id));
function openAdd(prefill = {}) {
  add.value = { stock_id: "", bought_on: todayTaipei(), shares: null, cost: null, ...prefill };
  picked.value = null;
  addOpen.value = true;
  msg.value = "";
}
const pickedLine = computed(() => {
  const s = picked.value;
  if (!s || s.stock_id !== add.value.stock_id) return "";
  return `${s.name || ""}${s.close != null ? `・最近收盤 ${price(s.close)}${s.close_date ? `（${shortDay(s.close_date)}）` : ""}` : "・還沒有收盤價"}`;
});
const addSum = computed(() => {
  const n = Number(add.value.shares), c = Number(add.value.cost);
  if (!(n > 0)) return "";
  const unit = addUs.value ? "US$" : "NT$";
  const lots = !addUs.value && n >= 1000 ? `（${Math.floor(n / 1000)} 張${n % 1000 ? `又 ${n % 1000} 股` : ""}）` : "";
  return `${sharesText(n)}${lots}${c > 0 ? `，成本共 ${moneyIn(n * c, unit)}` : ""}`;
});
async function saveAdd() {
  if (!add.value.stock_id || !(add.value.shares > 0)) { msg.value = "代號和股數要填"; return; }
  saving.value = true;
  try {
    await api.post("/holdings", { stock_id: add.value.stock_id, shares: add.value.shares, cost: add.value.cost ?? null,
      bought_on: add.value.bought_on || null, stop: null, note: "" });
    msg.value = `存好了：${add.value.stock_id} ${sharesText(add.value.shares)}。`;
    addOpen.value = false;
    await load();
  } catch (e) { msg.value = `沒存成功：${e.message}`; }
  saving.value = false;
}

// 一次貼上全部（bulk.js parseBulk）：先看預覽；同代號已經有一筆就改成這次的股數和成本
const BULK_EXAMPLE = "0050 1350 185.2\n00631L 2張 150\n2330 12 1000\nQQQ 3 480.5";
const bulkOpen = ref(false);
const bulkText = ref("");
const bulkRows = computed(() => parseBulk(bulkText.value));
const sameId = (r) => rows.value.filter((h) => String(h.stock_id).toUpperCase() === String(r.stock_id).toUpperCase());
// 代號查得到嗎（預覽就標出打錯或還沒有價格的；獨立審查 r10-12）
const known = ref({});
async function lookup(id) {
  if (!id || id in known.value) return;
  known.value = { ...known.value, [id]: null };
  try {
    const hit = (await api.get(`/stocks?q=${encodeURIComponent(id)}`)).find((s) => s.stock_id.toUpperCase() === id.toUpperCase());
    known.value = { ...known.value, [id]: hit || false };
  } catch { /* 略過 */ }
}
const bulkNote = (r) => {
  lookup(r.stock_id);
  const k = known.value[r.stock_id];
  const who = k ? `${k.name || ""}${k.close == null ? "・還沒有收盤價" : ""}` : k === false ? "找不到這個代號，請確認" : "";
  const n = sameId(r).length;
  const what = n === 1 ? "已經有這檔：改成這次的股數和成本（成本空白就留原本的）" : n > 1 ? `這檔已經登記了 ${n} 筆` : "新加入";
  return [who, what].filter(Boolean).join("・");
};
const bulkBad = computed(() => bulkRows.value.filter((r) => r.error || sameId(r).length > 1));
const bulkGood = computed(() => bulkRows.value.filter((r) => !r.error && sameId(r).length <= 1));
async function saveBulk() {
  saving.value = true;
  let n = 0, upd = 0;
  try {
    for (const r of bulkGood.value) {
      const old = sameId(r)[0];
      if (old) {
        await api.put(`/holdings/${old.id}`, { stock_id: old.stock_id, shares: r.shares, cost: r.cost ?? old.cost ?? null,
          bought_on: old.bought_on || null, stop: old.stop ?? null, note: old.note || "" });
        upd += 1;
      } else {
        await api.post("/holdings", { stock_id: r.stock_id, shares: r.shares, cost: r.cost, bought_on: null, stop: null, note: "" });
      }
      n += 1;
    }
    msg.value = `存好了：${n - upd ? `加入 ${n - upd} 檔` : ""}${n - upd && upd ? "、" : ""}${upd ? `改了 ${upd} 檔` : ""}。`;
    bulkOpen.value = false; bulkText.value = "";
  } catch (e) {
    msg.value = `加到第 ${n + 1} 檔（${bulkGood.value[n]?.stock_id}）時沒存成功：${e.message}。前面 ${n} 檔已經存了。`;
  }
  await load();
  saving.value = false;
}

// 從別的頁面帶代號過來（?add=0050&shares=…&cost=…）：先填好加入一檔
function prefill() {
  const q = route.query;
  if (!q.add) return;
  const num = (v) => (v == null || v === "" ? null : Number(v));
  openAdd({ stock_id: String(q.add), shares: num(q.shares), cost: num(q.cost) });
  msg.value = "先幫你填好了。股數、價格和日期改成實際成交的，再按「加入」。";
  router.replace({ query: {} });
}
onMounted(async () => { prefill(); loadSettings(); await load(); });
</script>

<style scoped>
.head { display: flex; align-items: center; justify-content: space-between; padding: 8px 4px 12px; }
.head h1 { font-size: var(--fs-h1); margin: 0; }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.grid label { display: grid; gap: 4px; font-size: var(--fs-small); color: var(--muted); }
.full { grid-column: 1 / -1; }
.actions { display: flex; gap: 10px; align-items: center; }
.danger { margin-left: auto; color: var(--up); }
.help { margin: 0; font-size: var(--fs-small); line-height: 1.5; }
.msg { margin: 0 4px 12px; }
.back { margin-left: 10px; }
.list { padding: 0 16px; }
.item { padding: 12px 0; border-bottom: 1px solid var(--line); color: var(--text); }
.head1 { display: grid; grid-template-columns: 1fr auto 14px; gap: 2px 10px; align-items: center; width: 100%; min-height: 52px; text-align: left;
  border: 0; border-radius: 0; background: none; padding: 0; color: var(--text); }
.head1 .l, .head1 .r { display: grid; gap: 2px; min-width: 0; }
.head1 .r { text-align: right; }
.head1 .id { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--fs-body); }
.head1 .sub { font-size: var(--fs-micro); }
.head1 .sub .nw { white-space: nowrap; }
.head1 .val { font-size: var(--fs-body); }
.head1 .pl { font-size: var(--fs-small); font-weight: 600; }
.head1 .miss { grid-column: 1 / -1; }
.item.open { background: color-mix(in srgb, var(--card-2) 60%, transparent); margin: 0 -16px; padding: 12px 16px; }
.chev { color: var(--muted); font-size: var(--fs-small); }
.addcard { display: grid; gap: 10px; }
.addgrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
.item:last-child { border-bottom: 0; }
.line1 { display: flex; align-items: center; gap: 8px; min-width: 0; }
.line1 strong { font-size: var(--fs-title); }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 1; }
.nums { display: flex; gap: 12px; align-items: baseline; margin-top: 6px; flex-wrap: wrap; font-size: var(--fs-body); }
.small { font-size: var(--fs-small); margin-top: 4px; }
.ledger { display: grid; gap: 8px; border-top: 1px solid var(--line); padding-top: 12px; }
.ltbl { font-size: var(--fs-small); }
.ltbl td, .ltbl th { padding: 6px 4px; }
.ltbl .kind, .ltbl th:nth-child(2) { text-align: left; white-space: normal; }
.entryform { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; }
.warn { color: var(--warn); margin: 0; }
.sellbox { display: grid; gap: 8px; border-top: 1px solid var(--line); padding-top: 12px; }
.sellrow { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.sellrow label { display: grid; gap: 4px; font-size: var(--fs-small); color: var(--muted); }
.trade { cursor: default; }
.check { display: flex; align-items: center; gap: 8px; font-size: var(--fs-small); }
.check input { width: auto; }
.ask p { margin: 0 0 10px; line-height: 1.5; }
.link { border: 0; background: none; padding: 0; margin-left: 8px; color: var(--muted); text-decoration: underline; font-size: var(--fs-small); }
h2 { font-size: var(--fs-title); margin: 20px 4px 8px; }
.headbtns { display: flex; gap: 8px; }
.total { display: grid; gap: 6px; }
.total .second { display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: center; border-top: 1px solid var(--line); padding-top: 10px; margin-top: 4px; }
.line1 .val { margin-left: auto; font-size: var(--fs-title); }
.nums .pl { margin-left: auto; font-weight: 600; }
.hint { font-size: var(--fs-small); color: var(--muted); }
.sum { margin: 0; font-size: var(--fs-body); color: var(--text); background: var(--card-2); border-radius: 8px; padding: 8px 10px; }
.sellquick { display: flex; flex-wrap: wrap; gap: 8px; }
.sellquick button { font-size: var(--fs-small); padding: 6px 10px; }
.tip { margin: 0 4px 12px; }
@media (max-width: 480px) { .grid { grid-template-columns: 1fr; } .sellrow { grid-template-columns: 1fr; } }
.bulk { display: grid; gap: 8px; }
.bulk textarea { width: 100%; font: inherit; border: 1px solid var(--line); background: var(--card); color: var(--text); border-radius: 10px; padding: 8px 10px; }
.bulkprev td, .bulkprev th { text-align: left; }
.bulkprev tr.bad td { color: var(--warn); }
.bulk .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
</style>
