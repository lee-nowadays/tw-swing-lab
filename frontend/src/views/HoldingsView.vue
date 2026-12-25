<template>
  <MeTabs />
  <header class="head">
    <h1>持倉</h1>
    <div v-if="!addOpen" class="headbtns">
      <NButton type="primary" @click="openAdd()"><Icon name="plus" />&nbsp;加入一檔</NButton>
    </div>
  </header>

  <!-- 加入一檔：代號、股數、均價、日期就好（使用者 12/22：不要那麼大的表單）；要連續登記就按「存好再登一檔」 -->
  <form v-if="addOpen" class="card addcard" @submit.prevent="saveAdd(false)">
    <strong>加入一檔</strong>
    <div class="pickrow">
      <StockPicker v-model="add.stock_id" @pick="onPick" />
      <span v-if="pickedLine" class="hint">{{ pickedLine }}</span>
    </div>
    <div class="fields">
      <NumField ref="sharesEl" v-model="add.shares" label="股數" unit="股" int :min="1" placeholder="例如 12000" />
      <NumField v-model="add.cost" label="均價" :unit="addUs ? '美元' : '元'" :placeholder="same ? '加買要填' : '可空白'" />
      <DateField v-model="add.bought_on" label="買進日期" />
    </div>
    <p v-if="addSum" class="hint">{{ addSum }}</p>
    <!-- 已經有這一檔：先選是加買還是改成這個數字（以前一律當加買，照券商庫存重登會變兩倍） -->
    <template v-if="same">
      <p class="hint strong">{{ same.stock_id }} 已經登記 {{ sharesText(same.shares) }}，這次是：</p>
      <div class="actions">
        <NButton type="primary" secondary :loading="saving" @click="saveSame('buy')">加買{{ add.shares > 0 ? `，變 ${sharesText(same.shares + add.shares)}` : "" }}</NButton>
        <NButton type="primary" secondary :loading="saving" @click="saveSame('match')">改成{{ add.shares > 0 ? ` ${sharesText(add.shares)}` : "這個股數" }}</NButton>
        <NButton @click="cancelAdd">取消</NButton>
      </div>
    </template>
    <div v-else class="actions">
      <NButton type="primary" attr-type="submit" :loading="saving">加入</NButton>
      <NButton secondary :loading="saving" @click="saveAdd(true)">存好再登一檔</NButton>
      <NButton @click="cancelAdd">取消</NButton>
    </div>
  </form>

  <p v-if="msg" ref="msgEl" class="muted msg">{{ msg }}</p>
  <div v-if="pnlAsk" class="card ask">
    <p>{{ pnlAsk.q }}</p>
    <div class="actions">
      <NButton type="primary" :loading="!!taking" @click="takePnl(true)">{{ pnlAsk.yes }}</NButton>
      <NButton :disabled="!!taking" @click="takePnl(false)">不要</NButton>
    </div>
  </div>

  <Loading v-if="loading" />
  <div v-else-if="error" class="card error retry">讀不到持倉：{{ error }}　<NButton size="small" @click="load">再試一次</NButton></div>
  <template v-if="loaded">
    <div v-if="!rows.length" class="card muted">還沒有持倉。按「<Icon name="plus" />&nbsp;加入一檔」照券商庫存登記。</div>
    <!-- 加總：一張卡，台股是主角，美股一行（設計審查 3） -->
    <div v-if="rows.length" class="card total">
      <template v-for="(t, i) in totalCards" :key="t.market">
        <template v-if="i === 0">
          <div class="muted">{{ t.market === "us" ? "美股（美元）" : "台股" }}・{{ t.n }} 檔{{ gapsText(t) }}<template v-if="t.costAmt">・成本 {{ moneyIn(t.costAmt, t.unit) }}</template></div>
          <div v-if="t.priced" class="money-big"><span class="cur">{{ t.unit }}</span>{{ money(t.value) }}</div>
          <div v-if="t.ret != null"><span class="pill" :class="sign(t.ret)">{{ signedMoney(t.pnl, "") }} · {{ pct(t.ret) }}</span></div>
        </template>
        <div v-else class="second">
          <span class="muted">{{ t.market === "us" ? "美股" : "台股" }}・{{ t.n }} 檔{{ gapsText(t) }}</span>
          <strong v-if="t.priced" class="num">{{ moneyIn(t.value, t.unit) }}</strong>
          <span v-if="t.ret != null" class="pill" :class="sign(t.ret)">{{ signedMoney(t.pnl, "") }} · {{ pct(t.ret) }}</span>
        </div>
      </template>
    </div>
    <!-- 每一檔：點一下往下展開明細 -->
    <div v-if="rows.length" class="card list">
      <div v-for="h in rows" :key="h.id" class="item" :class="{ open: openId === h.id }">
        <button class="head1" :aria-expanded="openId === h.id" @click="toggle(h.id)">
          <span class="top">
            <span class="id"><strong>{{ h.stock_id }}</strong> <span class="name">{{ h.name }}</span></span>
            <span class="val"><i class="wide">市值</i><b class="num">{{ amt(h).value == null ? "—" : moneyIn(amt(h).value, unitOf(h)) }}</b></span>
          </span>
          <span class="facts">
            <span class="c1"><i>股數</i><b class="num">{{ sharesText(h.shares).replace(" 股", "") }}</b></span>
            <span class="c2"><i>均價</i><b class="num">{{ price(h.cost) }}</b></span>
            <span class="c3"><i>現價</i><b class="num">{{ price(h.close) }}</b></span>
            <span class="pl"><i>賺賠</i><b class="num" :class="sign(amt(h).ret)">{{ amt(h).pnl == null ? "—" : `${signedMoney(amt(h).pnl, "")} · ${pct(amt(h).ret)}` }}</b></span>
          </span>
          <span class="chev" aria-hidden="true">{{ openId === h.id ? "▴" : "▾" }}</span>
          <span v-if="missingReason(h)" class="muted small miss">{{ missingReason(h) }}</span>
          <span v-if="oldCostNote(h)" class="muted small miss">{{ oldCostNote(h) }}</span>
          <span v-if="olds.has(h.id)" class="muted small miss">現價是 {{ shortDay(h.close_date) }} 的收盤，之後沒有新的</span>
          <span v-if="stopHit(h)" class="small miss stop">已到你設的停損價 {{ price(h.stop) }}</span>
        </button>
        <HoldingLedger v-if="openId === h.id" :holding="h" @changed="onChanged" @sold="onSold" @removed="onRemoved" />
      </div>
    </div>
    <p v-if="rows.length" class="muted small tip"><template v-if="closeDays(rows)">現價是 {{ closeDays(rows) }} 收盤；</template>賺賠已扣賣出的手續費（{{ discountText }}）和稅。</p>

    <p v-if="tradesErr" class="small tip error">賣出紀錄讀不到。<NButton text type="primary" size="small" @click="loadTrades">再試一次</NButton></p>
    <template v-if="trades.length">
      <h2>賣出紀錄 <span class="muted small"><template v-if="realized">合計 <span :class="sign(realized.sum)">{{ realized.text }}</span>（{{ realized.note }}）</template></span></h2>
      <div class="card list">
        <div v-for="t in trades" :key="t.id" class="item trade">
          <div class="line1">
            <strong>{{ t.stock_id }}</strong>
            <span class="name muted">{{ shortDay(t.sold_on) }} 賣 {{ money(t.shares) }} 股，{{ price(t.cost) }} → {{ price(t.price) }}</span>
            <strong class="num" :class="sign(t.pnl)">{{ tradePnl(t) }}</strong>
          </div>
          <div class="muted small">
            <template v-if="t.fees">手續費和稅約 {{ money(t.fees) }}</template>
            <NButton text size="small" class="del" @click="removeTrade(t)">刪掉這筆紀錄</NButton>
          </div>
        </div>
      </div>
    </template>
  </template>
</template>

<script setup>
import Icon from "../components/Icon.vue";
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import HoldingLedger from "../components/HoldingLedger.vue";
import DateField from "../components/DateField.vue";
import NumField from "../components/NumField.vue";
import StockPicker from "../components/StockPicker.vue";
import { NButton, useDialog } from "naive-ui";
import { ask } from "../ask.js";
import { api, money, pct, price, sign } from "../api.js";
import { todayTaipei } from "../when.js";
import { shortDay } from "../dates.js";
import { discountZhe, loadSettings, settings } from "../settings.js";
import { trackEditing } from "../fields.js";
import { addPnl, buyProblem, failText, matchShares, readNow, sendOnce, undoSale } from "../sell.js";
import { amounts, closeDays, gapsText, isUs, missingReason, moneyIn, oldCloses, oldCostNote, realizedTotal, sharesText, signedMoney, stopHit, totals, tradePnl } from "../holdings.js";
import { codeLike, resolveStock } from "../stocks.js";

const route = useRoute();
const router = useRouter();
const dialog = useDialog();

const rows = ref([]);
const loading = ref(true);
const loaded = ref(false);
const error = ref("");
const saving = ref(false);
const msg = ref("");
const msgEl = ref(null);
// 賣出、移出、刪紀錄是在下面按的，結果和「要不要算進本金」寫在最上面：看不到的話捲過去
async function sayTop(text) {
  msg.value = text;
  await nextTick();
  const r = msgEl.value?.getBoundingClientRect();
  if (r && (r.top < 60 || r.bottom > window.innerHeight - 90)) msgEl.value.scrollIntoView({ block: "center" });
}
const trades = ref([]);
const tradesErr = ref(false);
const realized = computed(() => realizedTotal(trades.value));
const toggle = (id) => { openId.value = openId.value === id ? null : id; msg.value = ""; };

// 持倉一到就先顯示，不等賣出紀錄（後端剛醒時 /trades 沒有上次存的可以先給）
async function loadRows() {
  if (!loaded.value) loading.value = true;
  try { rows.value = await api.get("/holdings"); loaded.value = true; error.value = ""; } catch (e) { error.value = e.message; }
  loading.value = false;
}
async function loadTrades() {
  try { trades.value = await api.get("/trades"); tradesErr.value = false; } catch { tradesErr.value = true; }
}
const load = () => Promise.all([loadRows(), loadTrades()]);

// 記完賣出（或刪掉記錯的）之後，問要不要把賺賠算進本金
const pnlDone = ref(null);
const taking = ref(null); // 正在存的那一題：存完之前照原樣留著，不要跟著本金變
const pnlAsk = computed(() => {
  if (taking.value) return taking.value;
  const x = pnlDone.value;
  if (!x || !x.pnl) return null;
  const key = x.market === "us" ? "capital_us" : "capital";
  const c = Number(settings[key]);
  if (!(c > 0)) return null;
  const d = x.undo ? -x.pnl : x.pnl;
  if (Math.round(c + d) === Math.round(c)) return null; // 不到一塊錢：本金一樣，不用問
  const unit = x.market === "us" ? "US$" : "NT$";
  const label = x.market === "us" ? "美股本金" : "台股本金";
  return x.undo
    ? { q: `之前有把這筆的賺賠算進${label}的話，要改回來嗎？本金會從 ${unit}${money(c)} 變成 ${unit}${money(Math.round(c + d))}。`, yes: "改回來" }
    : { q: `這筆${x.pnl >= 0 ? "賺" : "賠"} ${moneyIn(Math.abs(x.pnl), unit)}。要算進${label}嗎？本金從 ${unit}${money(c)} 變成 ${unit}${money(Math.round(c + d))}。`, yes: "算進去" };
});
const LATE = "本金改了，但還沒存到網站上，等一下會自動再存。";
watch(() => settings.unsaved, (u) => { if (!u && msg.value === LATE) msg.value = "本金改好了。"; });
async function takePnl(yes) {
  if (taking.value) return;
  const x = pnlDone.value;
  if (!yes || !x) { pnlDone.value = null; msg.value = "本金不變。"; return; }
  // 要先讀網站上最新的本金才改：這時關掉就沒改到，所以問題留著、說一聲
  taking.value = pnlAsk.value;
  msg.value = "正在改本金，先不要關掉…";
  pnlDone.value = null;
  const ok = await addPnl(x.market, x.undo ? -x.pnl : x.pnl);
  taking.value = null;
  if (ok === null) { pnlDone.value ??= x; msg.value = `本金沒有改：${settings.error}`; return; } // 問題留著，可以再按一次
  msg.value = ok ? "本金改好了。" : LATE;
}
// 問之前先重讀本金：問題裡寫的「從多少變成多少」才會是現在的。讀的時候又記了別筆，就只問後面那筆
let asks = 0;
async function askPnl(x) {
  pnlDone.value = null;
  const n = ++asks;
  await loadSettings(true);
  if (n === asks) pnlDone.value = x;
}
async function onChanged() { msg.value = ""; await load(); }
async function onSold(r) { askPnl({ pnl: r.pnl, market: r.market }); if (!r.left) openId.value = null; sayTop(r.text); await load(); }
async function onRemoved() { openId.value = null; sayTop("移出了。"); await load(); }
async function removeTrade(t) {
  if (!(await ask(dialog, `刪掉 ${t.stock_id} ${shortDay(t.sold_on)} 這筆賣出紀錄？賣掉的 ${money(t.shares)} 股會放回持倉。`, { yes: "刪掉", danger: true }))) return;
  try {
    const r = await undoSale(t);
    askPnl({ pnl: r.pnl, market: r.market, undo: true });
    sayTop(r.text);
  } catch (e) {
    if (e.unsure) pnlDone.value = null; // 可能已經刪了：那筆的賺賠先不要再問要不要算進本金
    sayTop(failText(e, "沒刪成功"));
  }
  await load();
}

const discountText = computed(() => `${discountZhe(settings.fee_discount || 1)} 折`);
const amt = (h) => amounts(h, settings.fee_discount);
const olds = computed(() => new Set(oldCloses(rows.value).map((h) => h.id)));
const unitOf = (h) => (h.market === "us" || isUs(h.stock_id) ? "US$" : "NT$");
const totalCards = computed(() => {
  const t = totals(rows.value, settings.fee_discount);
  return ["tw", "us"].filter((m) => t[m]).map((m) => ({ ...t[m], unit: m === "us" ? "US$" : "NT$" }));
});

// 加入一檔
trackEditing(() => addOpen.value);
const cancelAdd = () => { addOpen.value = false; msg.value = ""; };
const addUs = computed(() => isUs(add.value.stock_id));
const sharesEl = ref(null);
// 已經登記過的那一檔
const same = computed(() => rows.value.find((h) => String(h.stock_id).toUpperCase() === String(add.value.stock_id || "").trim().toUpperCase()) || null);
function onPick(s) { picked.value = s; nextTick(() => sharesEl.value?.focus()); }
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
function addProblem() {
  if ([add.value.shares, add.value.cost].some(Number.isNaN)) return "數字不對，沒有存";
  if (!add.value.stock_id || !(add.value.shares > 0)) return "代號和股數要填";
  return add.value.bought_on === "" ? "買進日期看不懂或在今天之後，沒有存。打 20251224 這樣就好" : "";
}
async function save(fn, again = false) {
  if (saving.value) return;
  msg.value = addProblem();
  if (msg.value) return;
  saving.value = true;
  try {
    const text = await fn();
    if (!text) { saving.value = false; return; }
    // 連續登記：表單留著，日期也留著（同一天買的不用再打）
    if (again) openAdd({ bought_on: add.value.bought_on }); else addOpen.value = false;
    msg.value = text;
    await load();
  } catch (e) { msg.value = failText(e); }
  saving.value = false;
}
// 打的字換成代號（打名稱、小寫、全形都可以）。找不到就不存；寫法像代號的（剛上市、還沒追蹤的美股）問一次再存
async function findStock() {
  const a = add.value;
  if (picked.value?.stock_id === a.stock_id) return a.stock_id;
  const s = await resolveStock(a.stock_id);
  // 用名稱找到、但沒有收盤價的個股：多半是同名的舊代號（已下市），問一次再存。ETF（00 開頭）沒有這種同名的
  const old = s && s.close == null && /^[1-9]\d{3}$/.test(s.stock_id) && s.stock_id !== codeLike(a.stock_id);
  if (old && !(await ask(dialog, `找到的是 ${s.stock_id} ${s.name}，網站沒有它的收盤價，可能已經下市。`, { yes: "就是這檔，加入", no: "回去改" }))) return "";
  if (s) { picked.value = s; return s.stock_id; }
  const code = codeLike(a.stock_id);
  if (!code) { msg.value = "找不到這檔，請從清單點一個"; return ""; }
  return (await ask(dialog, `資料庫裡還沒有 ${code}。代號沒打錯的話可以先加，有收盤價就會顯示。`, { yes: "沒打錯，加入", no: "回去改" })) ? code : "";
}
function saveAdd(again) {
  if (same.value) return; // 已經有這一檔：要先選加買還是改成
  save(async () => {
    const id = await findStock();
    if (!id) return "";
    const a = add.value;
    a.stock_id = id;
    // 別的分頁、別台可能剛登記過：看最新的清單，已經有就改成問加買還是改成，不要變兩列
    rows.value = await readNow("/holdings");
    if (same.value) return "";
    await sendOnce(() => api.post("/holdings", { stock_id: id, shares: a.shares, cost: a.cost ?? null, bought_on: a.bought_on || null, stop: null, note: "" }), async () => {
      rows.value = await readNow("/holdings");
      return same.value && same.value.shares === a.shares;
    });
    return `存好了：${id} ${sharesText(a.shares)}。`;
  }, again);
}
function saveSame(how) {
  save(async () => {
    const a = add.value, h = same.value;
    if (how === "buy") {
      msg.value = buyProblem({ price: a.cost }, "加買要填均價（這次的成交價），沒有存");
      if (msg.value) return "";
      const had = (await readNow("/holdings")).find((x) => x.id === h.id)?.shares;
      await sendOnce(() => api.post(`/holdings/${h.id}/entries`, { kind: "buy", date: a.bought_on || todayTaipei(), shares: a.shares, price: a.cost }),
        async () => (await readNow("/holdings")).find((x) => x.id === h.id)?.shares === had + a.shares);
      return `${h.stock_id} 加買 ${sharesText(a.shares)}，記好了。`;
    }
    await matchShares(h.id, a.shares, a.cost);
    return `${h.stock_id} 改成 ${sharesText(a.shares)}，存好了。`;
  });
}

// 從別的頁面帶代號過來（?add=0050&shares=…&cost=…）：先填好加入一檔
function prefill() {
  const q = route.query;
  if (!q.add) return;
  if (q.add === "1") { if (!addOpen.value) openAdd(); router.replace({ query: {} }); return; } // 今天頁「照券商庫存登記」：直接打開表單
  const num = (v) => (v == null || v === "" || Number.isNaN(Number(v)) ? null : Number(v));
  openAdd({ stock_id: String(q.add), shares: num(q.shares), cost: num(q.cost) });
  msg.value = "先幫你填好了。股數、價格和日期改成實際成交的，再按「加入」。";
  router.replace({ query: {} });
}
onMounted(async () => { prefill(); loadSettings(); await load(); });
</script>

<script>
// 填到一半的「加入一檔」和展開的那檔：放在頁面外面，換頁再回來還在（holder 中-3）；存好或取消才清，重新整理就沒了
const add = ref({ stock_id: "", bought_on: null, shares: null, cost: null });
const addOpen = ref(false);
const picked = ref(null);
const openId = ref(null);
</script>

<style scoped>
.head { display: flex; align-items: center; justify-content: space-between; padding: 8px 4px 12px; }
.head h1 { font-size: var(--fs-h1); margin: 0; }
.headbtns { display: flex; gap: 8px; }
.actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.msg { margin: 0 4px 12px; }
.ask p { margin: 0 0 10px; line-height: 1.5; }
.addcard { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
.pickrow { display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; max-width: 660px; }
.hint { margin: 0; font-size: var(--fs-small); color: var(--muted); }
.hint.strong { color: var(--text); }
.total { display: grid; gap: 6px; }
.total .second { display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: center; border-top: 1px solid var(--line); padding-top: 10px; margin-top: 4px; }
.list { padding: 0 16px; overflow: hidden; }
.item { padding: 12px 0; border-bottom: 1px solid var(--line); color: var(--text); }
.item:last-child { border-bottom: 0; }
.item.open { background: color-mix(in srgb, var(--card-2) 60%, transparent); margin: 0 -16px; padding: 12px 16px; }
/* 一列：手機兩行（名稱＋市值；股數、均價、現價、賺賠各有小標題），電腦排成一行對齊的欄 */
.head1 { display: grid; grid-template-columns: minmax(0, 1fr) 14px; gap: 6px 10px; align-items: center; width: 100%; text-align: left;
  border: 0; border-radius: 0; background: none; padding: 0; color: var(--text); }
.head1 i { display: block; font-style: normal; font-size: var(--fs-micro); line-height: 16px; color: var(--muted); }
.head1 b { font-weight: 500; font-size: var(--fs-body); white-space: nowrap; }
.head1 .top, .head1 .facts { grid-column: 1; display: flex; justify-content: space-between; gap: 12px; min-width: 0; }
/* 幾檔的股數、均價、現價上下對齊；賺賠的數字太長放不下時才折成兩行，不蓋到旁邊 */
.head1 .facts { display: grid; grid-template-columns: repeat(3, minmax(max-content, 1fr)) fit-content(100%); gap: 8px; }
.head1 .id { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.head1 .val { text-align: right; }
.head1 .val b, .head1 .pl b { font-weight: 600; }
.head1 .pl { text-align: right; min-width: 132px; }
.head1 .pl b { white-space: normal; }
.head1 .wide { display: none; }
.head1 .chev { grid-column: 2; grid-row: 1 / span 2; }
.head1 .miss { grid-column: 1 / -1; }
.chev { color: var(--muted); font-size: var(--fs-small); }
/* 一般的手機：不留最小寬度，股價破千、均價有小數時賺賠才會折成兩行，不壓到箭頭 */
@media (max-width: 429px) { .head1 .pl { min-width: 0; } }
/* 很窄的手機（或放大顯示）：賺賠自己一行，七位數才不會被切掉、壓到箭頭 */
@media (max-width: 374px) {
  .head1 .facts { grid-template-columns: repeat(3, minmax(max-content, 1fr)); }
  .head1 .pl { grid-column: 1 / -1; min-width: 0; }
}
@media (min-width: 760px) {
  .head1 { grid-template-columns: minmax(180px, 2fr) 1fr 1fr 1fr 1.3fr 1.6fr 14px; gap: 2px 16px; min-height: 44px; }
  .head1 .top, .head1 .facts { display: contents; }
  .head1 .wide { display: block; }
  .head1 .c1, .head1 .c2, .head1 .c3 { text-align: right; }
  .head1 .id { order: 1; } .head1 .c1 { order: 2; } .head1 .c2 { order: 3; } .head1 .c3 { order: 4; }
  .head1 .val { order: 5; } .head1 .pl { order: 6; } .head1 .chev { order: 7; grid-column: auto; grid-row: auto; } .head1 .miss { order: 8; }
}
.line1 { display: flex; align-items: center; gap: 8px; min-width: 0; }
.line1 strong { font-size: var(--fs-title); }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 1; }
.trade { cursor: default; }
.trade .name { white-space: normal; } /* 賣出價不能被切掉 */
.trade .del { margin-left: 12px; }
.small { font-size: var(--fs-small); margin-top: 4px; }
.head1 .stop { color: var(--warn); }
h2 { font-size: var(--fs-title); margin: 20px 4px 8px; }
.tip { margin: 0 4px 12px; }
</style>
