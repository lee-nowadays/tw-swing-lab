<!-- 持倉（使用者 12/25 選的「記一筆」）：這一頁只看；買賣、配息、改股數均價都從「記一筆」記，存之前先看到會變多少 -->
<template>
  <MeTabs />
  <h1 class="hide">持股</h1>
  <SayBox />
  <div class="hold page">
    <div class="content">
      <Loading v-if="loading && !loaded" />
      <div v-else-if="error" class="card error" role="alert">持股載入失敗：{{ error }}　<NButton size="small" @click="load">再試一次</NButton></div>
      <template v-if="loaded">
        <div v-if="!here.length" class="card"><p><b>尚無{{ market.us ? "美股" : "台股" }}持股</b></p></div>
        <template v-else>
          <!-- 總額：只看現在切到的那一邊，台股、美股不加在一起 -->
          <section class="card totals" aria-label="持股總計">
            <div v-for="t in totalCards" :key="t.market" class="tot">
              <div class="stat big full"><i>{{ market.us ? "美股" : "台股" }} {{ t.n }} 檔　總市值<template v-if="closes">　<span :class="{ warn: closes.old }">{{ closes.text }} 收盤</span></template></i><b class="num">{{ t.priced ? moneyIn(t.value, t.unit) : "—" }}</b></div>
              <div class="stat"><i>未實現損益</i><b :class="sign(t.ret)"><template v-if="t.ret != null"><span class="num">{{ signedMoney(t.pnl, t.unit) }}</span> <span class="num">{{ pct(t.ret) }}</span></template><template v-else>—</template></b></div>
              <div class="stat"><i>總成本</i><b class="num">{{ t.costAmt ? moneyIn(t.costAmt, t.unit) : "—" }}</b></div>
              <p v-if="gapsText(t)" class="muted full">{{ gapsText(t).replace(/^（|）$/g, "") }}</p>
            </div>
          </section>

          <!-- 台股、美股折合台幣加在一起：有美股才有這張 -->
          <section v-if="both" class="card both" :class="{ wait: !fxDone }" aria-label="台股加美股總市值" :aria-busy="!fxDone">
            <template v-if="both.rate">
              <div class="stat"><i>{{ both.tw ? "台股＋美股總市值（台幣）" : "美股總市值（台幣）" }}</i><b class="num">{{ moneyIn(both.sum) }}</b></div>
              <template v-if="both.tw">
                <div class="split" aria-hidden="true"><i :style="{ width: `${(1 - both.share) * 100}%` }" /></div>
                <p class="num"><span>台股 {{ moneyIn(both.tw) }}（{{ Math.round((1 - both.share) * 100) }}%）</span><span>美股 {{ moneyIn(both.usTwd) }}（{{ Math.round(both.share * 100) }}%）</span></p>
              </template>
              <p class="muted num">美元匯率 {{ both.rate.toFixed(2) }}（{{ shortDay(both.date) }}）{{ both.missing.length ? `，${both.missing.join("、")} 無股價，未計入` : "" }}</p>
            </template>
            <p v-else class="warn">美元匯率載入失敗，暫時無法合計台股和美股。</p>
          </section>

          <!-- 要看一下的事 -->
          <section v-if="look.length" class="todo" aria-label="提醒">
            <div v-for="x in look" :key="`${x.h.id}${x.kind}`">
              <div><p><b>{{ x.h.stock_id }}</b> {{ x.h.name }}</p><p class="warn">{{ x.text }}</p></div>
              <template v-if="x.kind === 'stop'"><NButton :aria-label="`修改停損價 ${label(x.h)}`" @click="openStock(x.h, true)">修改</NButton><NButton :aria-label="`刪除停損價 ${label(x.h)}`" @click="clearStop(x.h)">刪除</NButton></template>
              <NButton v-if="x.kind === 'split'" :aria-label="`${splitAct(x.h)} ${label(x.h)}`" @click="recordSplit(x.h)">{{ splitAct(x.h) }}</NButton>
              <NButton v-if="x.kind === 'cost'" :aria-label="`填寫均價 ${label(x.h)}`" @click="record({ kind: 'match', stock: x.h })">填寫均價</NButton>
            </div>
          </section>

          <!-- 每一檔：點了看這檔，右邊「記」直接記一筆 -->
          <section class="card list" aria-label="持股清單">
            <div class="cols" aria-hidden="true"><div><span v-for="t in ['股票', '股數', '均價', '收盤價', '市值', '損益', '報酬率']" :key="t">{{ t }}</span></div></div>
            <div v-for="{ h, a } in lines" :key="h.id" class="stock">
              <button :id="`h${h.id}`" type="button" class="see" @click="openStock(h)">
                <span class="id"><b>{{ h.stock_id }}</b><span>{{ h.name }}</span></span>
                <span class="pnl r num"><i class="lab">損益</i><span :class="sign(h.split ? null : a.ret)">{{ a.pnlText }}</span></span>
                <span class="mid"><span class="val num"><i class="lab">市值</i>{{ a.valueText }}</span><span v-if="stopHit(h)" class="flag warn">已達停損價</span></span>
                <span class="ret r num" :class="sign(h.split ? null : a.ret)">{{ pct(a.ret) }}</span>
                <span class="facts">
                  <span class="num"><i class="lab">股數</i>{{ sharesText(h.shares).replace(" 股", "") }}</span>
                  <span class="num"><i class="lab">均價</i><span :class="{ warn: h.cost == null }">{{ costText(h) }}</span></span>
                  <span class="num"><i class="lab">收盤價</i><span :class="{ warn: h.close == null }">{{ h.close == null ? "尚無" : price(h.close) }}</span></span>
                </span>
                <span v-if="h.split" class="old warn">{{ splitShort(h) }}</span>
                <span v-else-if="olds.has(h.id)" class="old muted">{{ oldText(h) }}</span>
              </button>
              <button type="button" class="does" :aria-label="`新增交易 ${label(h)}`" @click="record({ stock: h })">新增</button>
            </div>
          </section>
          <details class="foot how"><summary>損益計算方式</summary>{{ market.us ? "損益以美元計算，不含匯差，未扣除賣出手續費。" : `損益已扣除賣出手續費（${discountZhe(settings.fee_discount || 1)} 折）、證交稅。` }}</details>
        </template>
        <button v-if="there.length" type="button" class="otherside" @click="setMarket(market.us ? 'tw' : 'us')">查看{{ market.us ? "台股" : "美股" }}持股（{{ new Set(there.map((h) => h.stock_id)).size }} 檔） →</button>

        <!-- 最近記的：明細和賣出排在一起 -->
        <section v-if="feed.length || unread || (onlySales && all.length)" aria-label="交易紀錄">
          <div class="feedhead"><h2>交易紀錄</h2>
            <div v-if="sold.length" class="opts"><button v-for="[name, on] in [['全部', false], ['賣出', true]]" :key="name" type="button" class="opt" :aria-pressed="onlySales === on" @click="onlySales = on; showAll = false">{{ name }}</button></div>
          </div>
          <p v-if="onlySales && realized" class="foot">已實現損益 <b class="num" :class="sign(realized.sum)">{{ realized.text }}</b></p>
          <p v-if="unread" class="foot error">部分紀錄載入失敗。<NButton text type="primary" @click="load">再試一次</NButton></p>
          <div v-if="feed.length" class="card logs">
            <LogRow v-for="x in shown" :key="x.key" :x="x" @click="openLog(x)" />
            <button v-if="feed.length > shown.length" type="button" class="more" @click="showAll = true">查看全部 {{ feed.length }} 筆</button>
          </div>
        </section>
      </template>
    </div>

    <!-- 讀得到持倉之後才放「記一筆」：電腦在右邊一直開著，手機固定在下面 -->
    <template v-if="loaded">
      <aside v-if="wide" class="side card" aria-label="新增交易"><h2>{{ flowTitle }}</h2><RecordFlow @moved="top" /></aside>
      <div v-else class="bar"><NButton type="primary" @click="record()"><Icon name="plus" />&nbsp;{{ rows.length ? "新增交易" : "新增原有持股" }}</NButton></div>
    </template>
  </div>

  <Sheet v-if="stockOpen" :title="label(stockOpen)" :side="wide ? 'right' : 'bottom'" @close="openId = null">
    <StockPanel ref="panel" :key="stockOpen.id" :h="stockOpen" :notes="notes(stockOpen)" :set-stop="setStop" @record="recordFrom" @stop="clearStop" @open="openLog" @remove="remove" />
  </Sheet>
  <Sheet v-if="logOpen" :title="logOpen.t ? `賣出　${label(logOpen.t)}` : `${logOpen.name}　${label(logOpen.h)}`" :side="wide ? 'center' : 'bottom'" @close="logOpen = null">
    <SaleCard v-if="logOpen.t" :key="logOpen.key" :t="logOpen.t" @close="logOpen = null" />
    <EntryEdit v-else :key="logOpen.key" :x="logOpen" @close="logOpen = null" @remove="remove" />
  </Sheet>
  <Sheet v-if="flowOpen && !wide" ref="flowSheet" :title="flowTitle" tall @close="flowOpen = false"><RecordFlow closable @close="flowOpen = false" @moved="top" /></Sheet>

  <!-- 做完一件事的回報：畫面下面一條，過一會兒收起來；有「復原」的不自動收 -->
  <Teleport to="body">
    <div class="hold said" role="status"><div v-if="said" class="toast"><span>{{ said.text }}</span>
      <button v-if="said.act" type="button" @click="said.act[1](); said = null">{{ said.act[0] }}</button>
      <button type="button" class="icon" aria-label="關閉" @click="said = null"><Icon name="close" /></button></div></div>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, provide, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { NButton, useDialog } from "naive-ui";
import "../components/holdings/holdings.css";
import Icon from "../components/Icon.vue";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import SayBox from "../components/SayBox.vue";
import EntryEdit from "../components/holdings/EntryEdit.vue";
import LogRow from "../components/holdings/LogRow.vue";
import RecordFlow from "../components/holdings/RecordFlow.vue";
import SaleCard from "../components/holdings/SaleCard.vue";
import Sheet from "../components/holdings/Sheet.vue";
import StockPanel from "../components/holdings/StockPanel.vue";
import { api, getToday, pct, price, sign } from "../api.js";
import { ask } from "../ask.js";
import { useBook } from "../book.js";
import { shortDay } from "../dates.js";
import { trackEditing } from "../fields.js";
import { LATE, TAKING, capitalBack, changeCapital, draft, drafts, dropDrafts, filled, flow, halfKind, keyOf, start } from "../flow.js";
import { closeParts, gapsText, inTwd, moneyIn, oldCloses, realizedTotal, sharesText, signedMoney, stopHit, totals } from "../holdings.js";
import { market, marketOf, only, setMarket } from "../market.js";
import { splitAct, splitNote, splitShort } from "../look.js";
import { full } from "../full.js";
import { useWide } from "../media.js";
import { costText, doneText, label, records, stockLine, todos } from "../record.js";
import { delHolding, failText, putStop } from "../sell.js";
import { discountZhe, loadSettings, settings } from "../settings.js";
import { resolveStock } from "../stocks.js";

const route = useRoute(), router = useRouter(), dialog = useDialog();
const wide = useWide();
const book = useBook();
const { rows, trades, loading, loaded, error, load } = book;
// 這一頁只列現在切到的那一邊；記一筆不分，兩邊都能記
const here = computed(() => only(rows.value, market.cur)), there = computed(() => only(rows.value, market.us ? "tw" : "us"));
const sold = computed(() => only(trades.value, market.cur));
provide("book", book);

// ── 看的部分 ──────────────
const totalCards = computed(() => {
  const t = totals(here.value, settings.fee_discount)[market.cur];
  return t ? [{ ...t, unit: market.us ? "US$" : "NT$" }] : [];
});
// 收盤是哪一天；比應該有的那天舊就標橘色（today 讀不到就不標）
const today = ref(null), closes = computed(() => closeParts(here.value, today.value)[0]);
// 美元匯率：有登記美股才去讀
const fx = ref(null), fxDone = ref(false);
// 匯率一定比清單晚到：先照 30 算一份佔住位置、數字不顯示（.wait），不然到了的那一下整張清單往下跳，會按到別檔
const both = computed(() => inTwd(rows.value, fxDone.value ? fx.value : { rate: 30, date: rows.value[0]?.close_date }));
watch(() => rows.value.some((h) => marketOf(h) === "us"), (has) => {
  if (has && !fx.value) api.get("/us/fx").then((x) => { fx.value = x; }).catch(() => {}).finally(() => { fxDone.value = true; });
}, { immediate: true });
const lines = computed(() => here.value.map((h) => ({ h, a: stockLine(h, settings.fee_discount) })));
const look = computed(() => here.value.flatMap((h) => todos(h).map((x) => ({ ...x, h }))));
const olds = computed(() => new Set(oldCloses(rows.value).map((h) => h.id)));
const oldText = (h) => `收盤價為 ${shortDay(h.close_date)}，之後無新資料`;
const notes = (h) => [...todos(h).map((x) => x.text), ...(olds.value.has(h.id) ? [oldText(h)] : [])];

const FEW = 5; // 最近記的先列幾筆
const showAll = ref(false), onlySales = ref(false);
const all = computed(() => (book.settled.value ? records(rows.value, book.logs, trades.value).filter((x) => marketOf(x.t || x.h) === market.cur) : []));
const feed = computed(() => (onlySales.value && sold.value.length ? all.value.filter((x) => x.t) : all.value));
const shown = computed(() => (showAll.value ? feed.value : feed.value.slice(0, FEW)));
const unread = computed(() => book.settled.value && (book.tradesErr.value || Object.keys(book.logErrs).length > 0));
const realized = computed(() => realizedTotal(sold.value));

// ── 回報 ──────────────
const said = ref(null);
let timer;
// stay：還在做，等下一句來換掉
function say(text, act = null, stay = false) {
  clearTimeout(timer);
  said.value = { text, act };
  if (!act && !stay) timer = setTimeout(() => { said.value = null; }, 6000);
}
onBeforeUnmount(() => clearTimeout(timer));
provide("say", say);
// 開下一個面板：上一件事的回報收掉，不要蓋在新的上面，看起來像這次的（還可以按「復原」的、還在做的留著）
function hush() { if (said.value && !said.value.act && said.value.text !== TAKING) said.value = null; }
// 賣出刪掉之後：問要不要把本金改回來
async function askBack(t) {
  if (!full.on) return; // 本金那欄只剩 Claude 看（使用者 12/28）
  const q = await capitalBack(t);
  if (q && (await ask(dialog, q.text, q))) await giveBack(q);
}
async function giveBack(q) {
  say(TAKING, null, true);
  const r = await changeCapital(q.market, q.change);
  say(`${r.text}${r.late ? LATE : ""}`, r.ok ? null : ["再試一次", () => giveBack(q)]);
}
provide("askBack", askBack);

// ── 記一筆 ──────────────
const flowOpen = ref(false), flowSheet = ref(null);
const flowTitle = computed(() => ((flow.kind || flow.done?.kind) === "have" ? "新增原有持股" : "新增交易"));
const top = () => flowSheet.value?.top();
const half = () => !!flow.q || (flow.stock && filled(drafts[keyOf(flow.kind, flow.stock)]));
// 打開記一筆。x 可以先帶種類、股票；只帶股票就接著上次打到一半的，沒有就是買了。沒帶就接著上次的
function record(x) {
  if (x && !("kind" in x)) x = { ...x, kind: halfKind(x.stock) || "buy" };
  const step = !x?.kind ? 1 : x.stock ? 3 : 2;
  const same = x && flow.step === step && flow.kind === x.kind && flow.stock?.stock_id === x.stock?.stock_id && flow.stock?.id === x.stock?.id;
  if (!flow.saving && (flow.done || (x ? !same : !half()))) {
    start(x ? { ...x, step } : rows.value.length ? {} : { kind: "have", step: 2 });
  }
  hush();
  flowOpen.value = true;
}
// 記的是另一邊的股票：跟著切過去，才看得到剛記的
watch(() => flow.done || flow.added, (d) => {
  if (!d?.stock || marketOf(d.stock) === market.cur) return;
  setMarket(marketOf(d.stock));
  say(`已切換至${market.us ? "美股" : "台股"}持股`);
});
// 登記分割：股數照比例先算好給人核對，不會自己存；算不準的開照券商改，不先填
function recordSplit(h) {
  if (flow.saving) { record(); return; }
  const s = h.split;
  if (s.shares) Object.assign(draft("split", h), { shares: s.shares, date: s.date });
  record({ kind: s.shares ? "split" : "match", stock: h });
  flow.note = splitNote(h);
}
// 還在存就把面板關掉：結果寫在下面那一條
const shut = () => !wide.value && !flowOpen.value;
watch(() => flow.done || flow.added, (d) => { if (d && shut()) say(`已儲存：${label(d.stock)}　${doneText(d)}`); });
watch(() => flow.err, (t) => { if (t && shut()) say(t); });
async function recordFrom(kind) {
  const stock = stockOpen.value;
  openId.value = null;
  await nextTick(); // 面板先關好，再開下一個
  record({ kind, stock });
}

// ── 一檔、一筆 ──────────────
const openId = ref(null), logOpen = ref(null), panel = ref(null);
const stockOpen = computed(() => rows.value.find((h) => h.id === openId.value) || null);
async function openStock(h, stop = false) {
  hush();
  openId.value = h.id;
  if (stop) { await nextTick(); panel.value?.edit(true); }
}
// 點一筆：沒有明細的登記就是照券商改；其他看那一筆
function openLog(x) {
  hush();
  if (x.kind !== "first") { logOpen.value = x; return; }
  openId.value = null;
  record({ kind: "match", stock: x.h });
}
// 設、改、清停損價；清掉可以馬上復原
async function setStop(h, stop) {
  const was = h.stop;
  await putStop(h.id, stop);
  delete drafts[keyOf("stop", h)];
  await book.reload(h.id);
  if (stop == null) say(`${label(h)} 停損價已刪除`, ["復原", () => trySay(() => setStop(h, was))]);
  else say(`${label(h)} 停損價已設為 ${price(stop)}`);
}
async function trySay(fn, head) { try { await fn(); } catch (e) { say(failText(e, head)); } }
const clearStop = (h) => trySay(() => setStop(h, null));
async function remove(h) {
  if (!(await ask(dialog, `確定刪除 ${label(h)} 和所有交易紀錄？輸入錯誤才需要刪除，不會算進已實現損益。`, { yes: "刪除", danger: true }))) return;
  await trySay(async () => {
    await delHolding(h.id);
    dropDrafts(h);
    openId.value = null;
    logOpen.value = null;
    await book.reload();
    say(`${label(h)} 已刪除`);
  }, "刪除失敗");
}

// 填到一半、面板開著的時候，後端醒來不要整頁重畫
trackEditing(() => (flowOpen.value && !wide.value) || !!logOpen.value || !!openId.value || !!half());

// 從別的頁面帶過來：?add=1 直接登記；?add=代號&shares=…&cost=… 先填好；?split=、?see= 是今天頁點過來的那一檔
async function fromLink() {
  const q = route.query, seen = book.row(Number(q.split || q.see));
  if (seen) {
    router.replace({ query: {} });
    setMarket(marketOf(seen));
    if (q.split && seen.split) recordSplit(seen); else openStock(seen);
    return;
  }
  if (!q.add) return;
  router.replace({ query: {} });
  if (q.add === "1") { record({ kind: "have" }); return; }
  const num = (v) => (v == null || v === "" || Number.isNaN(Number(v)) ? null : Number(v));
  const code = String(q.add).toUpperCase(), h = book.held({ stock_id: code });
  const stock = h || (await resolveStock(code).catch(() => null)) || { stock_id: code, name: "", close: null };
  delete drafts[keyOf("have", stock)];
  Object.assign(draft("have", stock), { shares: num(q.shares), price: num(q.cost) });
  start({ kind: "have", stock, step: h ? 2 : 3, twice: h, note: "已預先帶入數字，請改成實際的成交資料再儲存。" });
  flowOpen.value = true;
}
watch(loaded, () => { if (!rows.value.length && !flow.kind) start({ kind: "have", step: 2 }); fromLink(); });
onMounted(() => { loadSettings(); load(); getToday().then((t) => { today.value = t; }).catch(() => {}); });
</script>
