<template>
  <MeTabs />
  <header class="head">
    <h1>持倉</h1>
    <div v-if="!formOpen && !bulkOpen" class="headbtns">
      <NButton @click="bulkOpen = true">一次貼上全部</NButton>
      <NButton type="primary" @click="openForm()">＋ 加入一檔</NButton>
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

  <form v-if="formOpen" ref="formEl" class="card grid" @submit.prevent="save">
    <strong class="full">{{ form.id ? `修改 ${form.stock_id}` : "加入持倉" }}</strong>
    <label class="full">股票代號
      <StockPicker v-model="form.stock_id" required @pick="picked = $event" />
      <span v-if="pickedLine" class="hint">{{ pickedLine }}</span>
    </label>
    <label>股數（零股也可以）<NInputNumber v-model:value="form.shares" :show-button="false" :min="1" :precision="0" placeholder="例如 17280"
      :disabled="ledgerOn" :input-props="{ inputmode: 'numeric', 'aria-label': '股數' }"><template #suffix>股</template></NInputNumber></label>
    <label>每股成本<NInputNumber v-model:value="form.cost" :show-button="false" :min="0" placeholder="照券商的成本均價" :disabled="ledgerOn"
      :input-props="{ inputmode: 'decimal', 'aria-label': '每股成本' }"><template #suffix>{{ formUs ? "美元" : "元" }}</template></NInputNumber></label>
    <p v-if="ledgerOn" class="full hint">股數和成本照下面的明細算，要改就加一筆明細（例如「調整成本」）。</p>
    <p v-if="formSum" class="full sum">{{ formSum }}</p>
    <label>買進日期<NDatePicker v-model:formatted-value="form.bought_on" value-format="yyyy-MM-dd" type="date" clearable
      :is-date-disabled="future" :input-readonly="true" /></label>
    <label>停損價<NInputNumber v-model:value="form.stop" :show-button="false" :min="0" placeholder="可空白" clearable
      :input-props="{ inputmode: 'decimal', 'aria-label': '停損價' }" /></label>
    <label class="full">備註<NInput v-model:value="form.note" placeholder="可空白" /></label>
    <div class="actions full">
      <NButton type="primary" attr-type="submit" :loading="saving">{{ form.id ? "儲存" : "加入" }}</NButton>
      <NButton @click="closeForm">取消</NButton>
      <NButton v-if="form.id" class="danger" type="error" secondary @click="remove(form)">刪掉</NButton>
    </div>
    <!-- 持倉明細（使用者 12/22）：轉倉沒有原本的買價，可以自己加「調整成本」 -->
    <div v-if="form.id" class="full ledger">
      <strong>明細</strong>
      <p v-if="!entries.length" class="muted small">還沒有明細。加第一筆時，會先把現在登記的 {{ sharesText(form.shares) }}、成本 {{ price(form.cost) }} 記成「開帳」，原本的數字不會不見。</p>
      <NTable v-else size="small" :single-line="false" class="ltbl">
        <thead><tr><th>日期</th><th>種類</th><th>股數</th><th>價格</th><th>之後成本</th><th></th></tr></thead>
        <tbody>
          <tr v-for="e in entries" :key="e.id">
            <td>{{ e.date.slice(2).replaceAll("-", "/") }}</td>
            <td class="kind">{{ kindName(e.kind) }}</td>
            <td class="num">{{ e.kind === "cash_dividend" || e.kind === "cost_adjust" ? "" : `${e.kind === "sell" ? "−" : "+"}${money(e.shares)}` }}</td>
            <td class="num">{{ e.kind === "cash_dividend" ? `NT$${money(e.amount)}` : price(e.price) }}</td>
            <td class="num">{{ price(e.after_cost) }}</td>
            <td><NButton v-if="e.kind !== 'sell' && e.kind !== 'open' || entries.length === 1" text type="error" size="small" @click="delEntry(e)">刪</NButton></td>
          </tr>
        </tbody>
      </NTable>
      <p v-if="ledgerSum && !ledgerSum.cost_known" class="warn small">有轉入沒填價格，平均成本先維持 {{ price(form.cost) }}；加一筆「調整成本」填券商上的成本均價就會對。</p>
      <div class="entryform">
        <NSelect v-model:value="entry.kind" :options="ENTRY_OPTIONS" aria-label="明細種類" class="kindsel" />
        <NDatePicker v-model:formatted-value="entry.date" value-format="yyyy-MM-dd" type="date" :is-date-disabled="future" :input-readonly="true" />
        <NInputNumber v-if="entryNeeds.shares" v-model:value="entry.shares" :show-button="false" :min="1" :precision="0" placeholder="股數"
          :input-props="{ inputmode: 'numeric', 'aria-label': '股數' }"><template #suffix>股</template></NInputNumber>
        <NInputNumber v-if="entryNeeds.price" v-model:value="entry.price" :show-button="false" :min="0"
          :placeholder="entry.kind === 'cost_adjust' ? '調整後每股成本' : entry.kind === 'transfer_in' ? '每股成本（不知道可空白）' : '每股價格'"
          :input-props="{ inputmode: 'decimal', 'aria-label': '價格' }"><template #suffix>元</template></NInputNumber>
        <NInputNumber v-if="entryNeeds.amount" v-model:value="entry.amount" :show-button="false" :min="0" placeholder="配息金額"
          :input-props="{ inputmode: 'numeric', 'aria-label': '金額' }"><template #prefix>NT$</template></NInputNumber>
        <NButton type="primary" :loading="saving" @click="addEntry">加一筆</NButton>
      </div>
      <p class="muted small">{{ entryHelp }}</p>
    </div>
    <div v-if="form.id" class="full sellbox">
      <strong>賣掉一部分或全部</strong>
      <div class="sellrow">
        <label>賣了幾股（零股也可以）<NInputNumber v-model:value="sell.shares" :show-button="false" :min="1" :max="form.shares" :precision="0"
          :placeholder="`最多 ${money(form.shares)}`" :input-props="{ inputmode: 'numeric', 'aria-label': '賣了幾股' }"><template #suffix>股</template></NInputNumber></label>
        <label>成交價<NInputNumber v-model:value="sell.price" :show-button="false" :min="0" placeholder="照券商成交回報填"
          :input-props="{ inputmode: 'decimal', 'aria-label': '成交價' }" /></label>
        <label>賣出日期<NDatePicker v-model:formatted-value="sell.sold_on" value-format="yyyy-MM-dd" type="date" :is-date-disabled="future" :input-readonly="true" /></label>
      </div>
      <div class="sellquick">
        <NButton size="small" @click="sell.shares = form.shares">全部 {{ sharesText(form.shares) }}</NButton>
        <NButton v-if="form.close" size="small" @click="sell.price = form.close">用最近收盤 {{ price(form.close) }}</NButton>
      </div>
      <p v-if="sellSum" class="sum">{{ sellSum }}</p>
      <NButton type="primary" :loading="saving" :disabled="!(sell.shares > 0) || !(sell.price > 0)" @click="doSell">記下賣出</NButton>
      <span class="muted small">只賣一部分也可以，剩下的留在持倉。會記下賺賠（扣掉手續費和證交稅）。「刪掉」只在登記錯的時候用，不會記賺賠。</span>
    </div>
    <p v-if="!form.id" class="muted full help">照券商庫存填股數（17 張又 280 股就填 17280）和平均成本。分幾次買可以合成一筆，也可以分開登記。</p>
  </form>
  <p v-if="msg" class="muted msg">{{ msg }}<RouterLink v-if="msg.startsWith('存好了') || msg.startsWith('記好了')" to="/today" class="back">回今天要做的事</RouterLink></p>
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
    <div v-if="!rows.length" class="card muted">還沒有持倉。按「一次貼上全部」或「＋ 加入一檔」照券商庫存登記，每一檔下面會寫規則現在的狀態（不是買賣建議）。</div>
    <div v-if="rows.length" class="totals">
      <div v-for="t in totalCards" :key="t.market" class="card total">
        <div class="tk">{{ t.market === "us" ? "美股（美元）" : "台股" }}・{{ t.n }} 檔</div>
        <div class="tv num">{{ moneyIn(t.value, t.unit) }}</div>
        <div class="td num">
          <span :class="sign(t.ret)">{{ signedMoney(t.pnl, t.unit) }}（{{ pct(t.ret) }}）</span>
          <span class="muted">成本 {{ moneyIn(t.costAmt, t.unit) }}</span>
        </div>
        <div v-if="t.missing.length" class="muted small">{{ t.missing.join("、") }} 還沒有收盤價，沒算進來</div>
        <div v-if="t.noCost.length" class="muted small">{{ t.noCost.join("、") }} 沒填成本，只算進市值</div>
      </div>
    </div>
    <div v-if="rows.length" class="card list">
      <button v-for="h in rows" :key="h.id" class="item" @click="openForm(h)">
        <div class="line1">
          <strong>{{ h.stock_id }}</strong><span class="name">{{ h.name }}</span>
          <strong class="num val">{{ amt(h).value == null ? "—" : moneyIn(amt(h).value, unitOf(h)) }}</strong>
        </div>
        <div class="nums">
          <span class="num">{{ sharesText(h.shares) }}</span>
          <span class="num muted">成本 {{ price(h.cost) }} → 現價 {{ price(h.close) }}</span>
          <span v-if="amt(h).pnl != null" class="num pl" :class="sign(amt(h).ret)">{{ signedMoney(amt(h).pnl, unitOf(h)) }}（{{ pct(amt(h).ret) }}）</span>
        </div>
        <div v-if="missingReason(h)" class="muted small">{{ missingReason(h) }}</div>
        <div v-if="h.stop" class="muted small">停損 {{ price(h.stop) }}<template v-if="h.close">（距 {{ pct(h.stop / h.close - 1) }}）</template></div>
        <!-- 規則現在的狀態（只是資訊；site.js holdingRuleCards） -->
        <div v-for="l in ruleLines[h.id] || []" :key="l" class="muted small">{{ l }}</div>
      </button>
    </div>
    <p v-if="rows.length" class="muted small tip">點一檔可以修改、記下賣出或刪掉。現價是 {{ closeDates }} 收盤；台股賺賠已扣掉賣出的手續費（{{ discountText }}）和證交稅的估計，跟券商 App 算法一樣。</p>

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
            <NButton text size="small" class="link" @click="removeTrade(t)">刪掉這筆紀錄</NButton>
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
import { NButton, NDatePicker, NInput, NInputNumber, NSelect, NTable, useDialog } from "naive-ui";
import { ask } from "../ask.js";
import { api, getToday, money, pct, price, sign } from "../api.js";
import { todayTaipei } from "../when.js";
import { loadSettings, settings } from "../settings.js";
import { addPnl, recordSale, undoSale } from "../sell.js";
import { holdingRuleCards } from "../site.js";
import { parseBulk } from "../bulk.js";
import StockPicker from "../components/StockPicker.vue";
import { amounts, isUs, missingReason, moneyIn, sharesText, signedMoney, totals } from "../holdings.js";

const route = useRoute();
const router = useRouter();

const rows = ref([]);
const ruleLines = ref({}); // holding_id → 規則現在的狀態那幾句
const loading = ref(true);
const error = ref("");
const saving = ref(false);
const msg = ref("");
const formOpen = ref(false);
const formEl = ref(null);
const empty = () => ({ id: null, stock_id: "", shares: null, cost: null, bought_on: "", stop: null, note: "" });
const form = ref(empty());
const trades = ref([]);
const realized = computed(() => trades.value.filter((t) => t.market !== "us" && t.pnl != null).reduce((a, t) => a + t.pnl, 0));
const sell = ref({ shares: null, price: null, sold_on: "" });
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
    : { q: `這筆${x.pnl >= 0 ? "賺" : "賠"} ${unit}${money(Math.abs(x.pnl))}。要算進${label}嗎？算進去：本金從 ${unit}${money(c)} 變成 ${unit}${money(Math.round(c + d))}，網站的風險數字照你實際有的錢算。不要：本金不變。`, yes: "算進去" };
});
function takePnl(yes) {
  const x = pnlDone.value;
  if (yes && x) addPnl(x.market, x.undo ? -x.pnl : x.pnl);
  msg.value = yes ? "本金改好了。" : "本金不變。";
  pnlDone.value = null;
}

const today = todayTaipei();
const discountText = computed(() => `${Math.round((settings.fee_discount || 1) * 100) / 10} 折`);
const amt = (h) => amounts(h, settings.fee_discount);
const unitOf = (h) => (h.market === "us" || isUs(h.stock_id) ? "US$" : "NT$");
const totalCards = computed(() => {
  const t = totals(rows.value, settings.fee_discount);
  return ["tw", "us"].filter((m) => t[m]).map((m) => ({ ...t[m], unit: m === "us" ? "US$" : "NT$" }));
});
const closeDates = computed(() => [...new Set(rows.value.map((h) => h.close_date).filter(Boolean).map(String))].sort().map((d) => d.slice(5).replace("-", "/")).join("、") || "最近一天");
// 持倉明細
const BULK_EXAMPLE = "0050 1350 185.2\n00631L 2張 150\n2330 12 1000\nQQQ 3 480.5";
const dialog = useDialog();
// 日期不能選未來（台灣時間的今天以後）
const ymd = (ts) => { const d = new Date(ts); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const future = (ts) => ymd(ts) > todayTaipei();
const ENTRY_KINDS = [["cost_adjust", "調整成本"], ["buy", "買進"], ["transfer_in", "轉入（從別家券商）"], ["stock_dividend", "配股"],
  ["split", "分割（多出來的股數）"], ["cash_dividend", "配息（只記錄）"]];
const ENTRY_OPTIONS = ENTRY_KINDS.map(([value, label]) => ({ value, label }));
const KIND_NAME = { open: "開帳", sell: "賣出", ...Object.fromEntries(ENTRY_KINDS) };
const kindName = (k) => KIND_NAME[k] || k;
const entries = ref([]);
const ledgerSum = ref(null);
const ledgerOn = computed(() => !!form.value.id && entries.value.length > 0);
const newEntry = () => ({ kind: "cost_adjust", date: todayTaipei(), shares: null, price: null, amount: null });
const entry = ref(newEntry());
const entryNeeds = computed(() => {
  const k = entry.value.kind;
  return { shares: k !== "cost_adjust" && k !== "cash_dividend", price: ["cost_adjust", "buy", "transfer_in"].includes(k), amount: k === "cash_dividend" };
});
const entryHelp = computed(() => ({
  cost_adjust: "從這天起，平均成本改成你填的每股成本（股數不變）。轉倉之後照新券商的成本均價填。",
  buy: "又買了一些：股數加上去，成本照這次的價格平均。",
  transfer_in: "從別家券商轉進來的股數。不知道當時買價可以空白，之後再加一筆「調整成本」。",
  stock_dividend: "配股：股數變多、總成本不變，平均成本會變低。",
  split: "分割：填多出來的股數（例如 1 股分成 4 股，1,000 股就填 3000）。",
  cash_dividend: "配息只記下來，不改成本。",
})[entry.value.kind]);
async function loadEntries(hid) {
  entries.value = []; ledgerSum.value = null;
  if (!hid) return;
  try { const r = await api.get(`/holdings/${hid}/entries`); entries.value = r.entries; ledgerSum.value = r.summary; } catch { /* 舊後端沒有 */ }
}
async function afterLedger(r) {
  entries.value = r.entries; ledgerSum.value = r.summary;
  await load();
  const h = rows.value.find((x) => x.id === form.value.id);
  if (h) form.value = { ...form.value, shares: h.shares, cost: h.cost };
}
async function addEntry() {
  const body = { ...entry.value };
  for (const k of ["shares", "price", "amount"]) if (body[k] === "" || body[k] == null || !entryNeeds.value[k]) body[k] = null;
  saving.value = true;
  try { await afterLedger(await api.post(`/holdings/${form.value.id}/entries`, body)); entry.value = newEntry(); msg.value = "明細加好了"; }
  catch (e) { msg.value = `明細沒加成功：${e.message}`; }
  saving.value = false;
}
async function delEntry(e) {
  if (!(await ask(dialog, `刪掉 ${e.date} 這筆「${kindName(e.kind)}」？股數和成本會照剩下的明細重算。`, { yes: "刪掉", danger: true }))) return;
  try { await afterLedger(await api.del(`/holdings/${form.value.id}/entries/${e.id}`)); } catch (err) { msg.value = `沒刪成功：${err.message}`; }
}

// 選了代號：帶出名稱和最近收盤（不自動填成本，成本照券商填）
const picked = ref(null);
const formUs = computed(() => isUs(form.value.stock_id));
const pickedLine = computed(() => {
  const s = picked.value;
  if (!s || s.stock_id !== form.value.stock_id) return "";
  return `${s.name || ""}${s.close != null ? `・最近收盤 ${price(s.close)}${s.close_date ? `（${String(s.close_date).slice(5).replace("-", "/")}）` : ""}` : "・還沒有收盤價"}`;
});
const formSum = computed(() => {
  const n = Number(form.value.shares), c = Number(form.value.cost);
  if (!(n > 0)) return "";
  const unit = formUs.value ? "US$" : "NT$";
  const lots = !formUs.value && n >= 1000 ? `（${Math.floor(n / 1000)} 張${n % 1000 ? `又 ${n % 1000} 股` : ""}）` : "";
  return `${sharesText(n)}${lots}${c > 0 ? `，成本共 ${moneyIn(n * c, unit)}` : ""}`;
});
const sellSum = computed(() => {
  const n = Number(sell.value.shares), p = Number(sell.value.price);
  if (!(n > 0 && p > 0)) return "";
  const unit = formUs.value ? "US$" : "NT$";
  const c = Number(form.value.cost);
  const pnl = c > 0 ? (p - c) * n : null;
  return `賣 ${sharesText(n)}，成交金額 ${moneyIn(n * p, unit)}${pnl != null ? `，未扣費用約 ${signedMoney(pnl, unit)}` : ""}`;
});

async function load() {
  loading.value = true;
  try { rows.value = await api.get("/holdings"); error.value = ""; } catch (e) { error.value = e.message; }
  try { trades.value = await api.get("/trades"); } catch { trades.value = []; }
  loading.value = false;
  // 規則現在的狀態（0050／00631L 不在這裡，看「今天要做的事」的 ETF 換檔規則狀態）
  try {
    const t = await getToday(true);
    ruleLines.value = Object.fromEntries(holdingRuleCards(t.holding_rules, t.alerts).map((r) => [r.holding_id, r.lines]));
  } catch { /* 略過 */ }
}
async function openForm(h) {
  form.value = h ? { ...empty(), ...h, bought_on: h.bought_on || "" } : { ...empty(), bought_on: todayTaipei() };
  picked.value = h ? { stock_id: h.stock_id, name: h.name, close: h.close, close_date: h.close_date } : null;
  entry.value = newEntry();
  loadEntries(h?.id);
  sell.value = { shares: null, price: null, sold_on: todayTaipei() };
  formOpen.value = true;
  msg.value = "";
  await nextTick();
  formEl.value?.scrollIntoView({ behavior: "smooth", block: "start" });
}
function closeForm() { formOpen.value = false; form.value = empty(); }
// 一次貼上全部（bulk.js parseBulk）：先看預覽，全部看得懂才加入；一筆一筆加，中途失敗就停在那筆並說明
const bulkOpen = ref(false);
const bulkText = ref("");
const bulkRows = computed(() => parseBulk(bulkText.value));
const bulkGood = computed(() => bulkRows.value.filter((r) => !r.error && sameId(r).length <= 1));
const bulkBad = computed(() => bulkRows.value.filter((r) => r.error || sameId(r).length > 1));
// 同代號已經登記過：改成這次貼的股數和成本（不會變兩筆）；登記了兩筆以上的要到列表裡自己改（獨立審查 d-8）
const sameId = (r) => rows.value.filter((h) => String(h.stock_id).toUpperCase() === String(r.stock_id).toUpperCase());
const bulkNote = (r) => {
  const n = sameId(r).length;
  return n === 1 ? "已經有這檔：改成這次的股數和成本（成本空白就留原本的）" : n > 1 ? `這檔已經登記了 ${n} 筆，請先在列表裡合成一筆` : "新加入";
};
async function saveBulk() {
  saving.value = true;
  let n = 0, upd = 0;
  try {
    for (const r of bulkGood.value) {
      const old = sameId(r)[0];
      if (old) {
        const { id, ...keep } = old;
        await api.put(`/holdings/${id}`, { stock_id: keep.stock_id, shares: r.shares, cost: r.cost ?? keep.cost ?? null, bought_on: keep.bought_on || null,
          stop: keep.stop ?? null, note: keep.note || "" });
        upd += 1;
      } else {
        await api.post("/holdings", { stock_id: r.stock_id, shares: r.shares, cost: r.cost, bought_on: null, stop: null, note: "" });
      }
      n += 1;
    }
    msg.value = `存好了：${n - upd ? `加入 ${n - upd} 檔` : ""}${n - upd && upd ? "、" : ""}${upd ? `改了 ${upd} 檔` : ""}。`;
    bulkOpen.value = false; bulkText.value = "";
  } catch (e) {
    msg.value = `加到第 ${n + 1} 檔（${bulkGood.value[n]?.stock_id}）時沒存成功：${e.message}。前面 ${n} 檔已經存了，預覽裡請刪掉它們再按一次。`;
  }
  await load();
  saving.value = false;
}
async function save() {
  if (!form.value.stock_id || !(form.value.shares > 0)) { msg.value = "代號和股數要填"; return; }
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
  if (close && Math.abs(sell.value.price / close - 1) > 0.1
    && !(await ask(dialog, `成交價 ${sell.value.price} 和最近收盤價 ${close} 差了一成以上，確定沒打錯？`, { yes: "沒打錯，記下來" }))) {
    msg.value = "沒記：成交價和最近收盤差一成以上，確認後再按一次「記下賣出」。";
    return;
  }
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
  if (!(await ask(dialog, `刪掉 ${t.stock_id} ${t.sold_on} 這筆賣出紀錄？賣掉的 ${money(t.shares)} 股會放回持倉。`, { yes: "刪掉", danger: true }))) return;
  try {
    const r = await undoSale(t);
    msg.value = r.text;
    pnlDone.value = { pnl: r.pnl, market: r.market, undo: true };
  } catch (e) { msg.value = `沒刪成功：${e.message}`; }
  await load();
}
async function remove(h) {
  if (!(await ask(dialog, `把 ${h.stock_id} ${h.name || ""}移出持倉？只在登記錯的時候用，不會記賺賠。`, { yes: "移出", danger: true }))) return;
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
.small { font-size: 0.82rem; margin-top: 4px; }
.ledger { display: grid; gap: 8px; border-top: 1px solid var(--line); padding-top: 12px; }
.ltbl { font-size: 0.85rem; }
.ltbl td, .ltbl th { padding: 6px 4px; }
.ltbl .kind, .ltbl th:nth-child(2) { text-align: left; white-space: normal; }
.entryform { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; }
.warn { color: var(--warn); margin: 0; }
.sellbox { display: grid; gap: 8px; border-top: 1px solid var(--line); padding-top: 12px; }
.sellrow { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.sellrow label { display: grid; gap: 4px; font-size: 0.82rem; color: var(--muted); }
.trade { cursor: default; }
.check { display: flex; align-items: center; gap: 8px; font-size: 0.88rem; }
.check input { width: auto; }
.ask p { margin: 0 0 10px; line-height: 1.5; }
.link { border: 0; background: none; padding: 0; margin-left: 8px; color: var(--muted); text-decoration: underline; font-size: 0.8rem; }
h2 { font-size: 1.05rem; margin: 20px 4px 8px; }
.headbtns { display: flex; gap: 8px; }
.totals { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
.total { display: grid; gap: 4px; }
.tk { color: var(--muted); font-size: 0.85rem; }
.tv { font-size: 1.6rem; font-weight: 700; }
.td { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; font-size: 0.95rem; }
.line1 .val { margin-left: auto; font-size: 1.05rem; }
.nums .pl { margin-left: auto; font-weight: 600; }
.hint { font-size: 0.82rem; color: var(--muted); }
.sum { margin: 0; font-size: 0.9rem; color: var(--text); background: var(--card-2); border-radius: 8px; padding: 8px 10px; }
.sellquick { display: flex; flex-wrap: wrap; gap: 8px; }
.sellquick button { font-size: 0.85rem; padding: 6px 10px; }
.tip { margin: 0 4px 12px; }
@media (max-width: 480px) { .grid { grid-template-columns: 1fr; } .sellrow { grid-template-columns: 1fr; } }
.bulk { display: grid; gap: 8px; }
.bulk textarea { width: 100%; font: inherit; border: 1px solid var(--line); background: var(--card); color: var(--text); border-radius: 10px; padding: 8px 10px; }
.bulkprev td, .bulkprev th { text-align: left; }
.bulkprev tr.bad td { color: var(--warn); }
.bulk .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
</style>
