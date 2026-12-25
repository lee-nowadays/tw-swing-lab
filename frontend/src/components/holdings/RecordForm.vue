<!-- 記一筆的第三步：填數字，下面馬上看到會變成多少 -->
<template>
  <form class="rec" novalidate @submit.prevent="save(false)" @keydown.enter.capture="next">
    <p v-if="flow.note" class="muted">{{ flow.note }}</p>
    <div class="fields" data-first>
      <NumField v-if="k.shares" v-model="v.shares" :label="k.shares" int :min="1" :max="kind === 'sell' ? h.shares : undefined" :must="must(v.shares)" placeholder="例如 12000">
        <template v-if="kind === 'sell'" #suffix><button type="button" class="mini" @click="v.shares = h.shares">全部</button></template>
      </NumField>
      <NumField v-if="k.price" v-model="v.price" :label="`${k.price}${usd}`" :min="kind === 'sell' ? 0.01 : 0" :must="blankPrice ? '' : must(v.price)" :placeholder="blankPrice ? '可空白' : ''">
        <template v-if="close != null && ['buy', 'sell'].includes(kind)" #suffix><button type="button" class="mini" @click="v.price = close">收盤價</button></template>
      </NumField>
      <NumField v-if="k.amount" v-model="v.amount" class="full" :label="`${k.amount}${usd}`" :unit="usd ? '' : '元'" :min="0.01" :must="must(v.amount)" />
    </div>

    <!-- 照券商改、股數變少：先問是不是賣掉了，賣掉的記成賣出 -->
    <div v-if="gone" class="less">
      <p :class="{ warn: tried && !v.why }">少了 {{ sharesText(gone) }}，是賣掉了嗎？{{ tried && !v.why ? "先選一個" : "" }}</p>
      <div class="opts">
        <button type="button" class="opt" :aria-pressed="v.why === 'sold'" @click="v.why = 'sold'">賣掉了</button>
        <button type="button" class="opt" :aria-pressed="v.why === 'wrong'" @click="v.why = 'wrong'">原本登記錯</button>
      </div>
      <template v-if="v.why === 'sold'">
        <NumField v-model="v.soldPrice" :label="`賣出價${usd}`" :min="0.01" :must="must(v.soldPrice)">
          <template v-if="close != null" #suffix><button type="button" class="mini" @click="v.soldPrice = close">收盤價</button></template>
        </NumField>
        <DateField v-model="v.soldDate" label="賣出日期" :days="recent" :must="must(v.soldDate)" />
      </template>
    </div>

    <NowBox v-bind="box" aria-live="polite" />
    <DateField v-if="hasDate" v-model="v.date" :label="blankDate ? '買進日期（可空白）' : '日期'" :days="blankDate && kind !== 'buy' ? [['今天', today], ['不記得', null]] : recent" :must="blankDate ? '' : must(v.date)" />

    <div class="end">
      <p v-if="err" class="error" role="alert">{{ err }}</p>
      <div v-if="kind === 'have'" class="two more">
        <NButton attr-type="submit" :loading="saving">記下來</NButton>
        <NButton type="primary" :loading="saving" @click="save(true)">記下來，再加一檔</NButton>
      </div>
      <NButton v-else type="primary" block attr-type="submit" :loading="saving">記下來</NButton>
    </div>
  </form>
</template>

<script setup>
import { computed, inject, ref, watch } from "vue";
import { NButton, useDialog } from "naive-ui";
import DateField from "../DateField.vue";
import NumField from "../NumField.vue";
import NowBox from "./NowBox.vue";
import { price } from "../../api.js";
import { ask } from "../../ask.js";
import { capitalOffer, draft, drafts, flow, keyOf, noteCapital, start, write } from "../../flow.js";
import { isUs, sharesText } from "../../holdings.js";
import { sharesOn } from "../../ledger.js";
import { ASK, changes, dividendRows, nowRows, recentDays } from "../../record.js";
import { failText } from "../../sell.js";
import { todayTaipei } from "../../when.js";

const props = defineProps({ kind: { type: String, required: true }, stock: { type: Object, required: true } });
const book = inject("book"), dialog = useDialog();
const k = ASK[props.kind], id = props.stock.stock_id, usd = isUs(id) ? "（美元）" : "", today = todayTaipei();
const h = computed(() => book.held(props.stock));
const entries = computed(() => (h.value && book.logs[h.value.id]?.entries) || []);
const v = draft(props.kind, props.stock, h.value);
watch(h, (x) => { if (x) draft(props.kind, props.stock, x); }); // 照券商改：持倉更新了，沒動過的欄位跟著換
const close = computed(() => h.value?.close ?? props.stock.close ?? null);
const recent = computed(() => recentDays(today, props.stock.close_date || book.lastClose(id)));
const before = computed(() => book.snap(h.value));

// 新的一檔、照券商改：填的是買進日期，記不得可以空白；照券商改而且有明細的，記在今天，不用填
const blankDate = computed(() => !h.value || props.kind === "match");
const hasDate = computed(() => !(props.kind === "match" && entries.value.length));
const blankPrice = computed(() => !h.value || props.kind === "transfer_in" || (props.kind === "match" && !entries.value.length));
const tried = ref(false), saving = ref(false), err = ref("");
const must = (x) => (tried.value && x == null ? "要填" : "");

const gone = computed(() => (props.kind === "match" && v.shares > 0 && v.shares < before.value.shares ? before.value.shares - v.shares : 0));
const good = (x) => x != null && x !== "" && !Number.isNaN(x);
const ready = computed(() => {
  const x = v, okOrBlank = (y, blank) => good(y) || (blank && y == null);
  return (!k.shares || good(x.shares)) && (!k.price || okOrBlank(x.price, blankPrice.value)) && (!k.amount || good(x.amount))
    && (!hasDate.value || okOrBlank(x.date, blankDate.value)) && (!gone.value || x.why === "wrong" || (x.why === "sold" && good(x.soldPrice) && good(x.soldDate)));
});
const values = () => ({ shares: v.shares, price: v.price, amount: v.amount, date: v.date,
  sold: gone.value && v.why === "sold" ? { shares: gone.value, price: v.soldPrice, date: v.soldDate } : null });
// 先算會變成多少，不存
function guess(n) {
  const was = { h: h.value, entries: entries.value };
  if (props.kind !== "match" || !n.sold) {
    let shares = n.shares;
    if (props.kind === "split") {
      const had = sharesOn(h.value, entries.value, n.date);
      if (shares <= had) throw new Error(`要比分割前的 ${sharesText(had)}多`);
      shares -= had;
    }
    return book.tryIt(was, { kind: props.kind, ...n, shares, ...(hasDate.value ? {} : { date: undefined }) });
  }
  const sold = book.tryIt(was, { kind: "sell", ...n.sold });
  return { ...book.tryIt(sold, { kind: "match", ...n, ...(hasDate.value ? {} : { date: undefined }) }), sale: sold.sale };
}
const asSnap = (r) => ({ shares: r.h?.shares || 0, cost: r.h?.cost ?? null, dividends: r.dividends });
const preview = computed(() => {
  if (!ready.value) return null;
  try { const r = guess(values()); return { after: asSnap(r), sale: r.sale }; } catch (e) { return { error: e.message }; }
});
const box = computed(() => {
  const p = preview.value;
  if (p?.error) return { notes: [{ text: p.error, warn: true }] };
  if (p) return changes(props.kind, id, before.value, p.after, values(), p.sale);
  return { rows: props.kind === "cash_dividend" ? dividendRows(id, before.value) : nowRows(before.value) };
});

// 按 Enter：後面還有沒填的數字就跳過去，沒有就記下來
function next(e) {
  if (e.isComposing || e.target.tagName !== "INPUT") return;
  const all = [...e.currentTarget.querySelectorAll(".fields input")], at = all.indexOf(e.target);
  const rest = at >= 0 && all.slice(at + 1).find((x) => !x.value);
  if (rest) { e.preventDefault(); rest.focus(); } else if (props.kind === "have") { e.preventDefault(); save(true); }
}
async function save(more) {
  if (saving.value) return;
  tried.value = true;
  err.value = "";
  if (!ready.value) { err.value = gone.value && !v.why ? "" : "有一格沒填好，還沒有存"; return; }
  if (preview.value.error) return; // 上面已經寫了為什麼記不進去
  const n = values(), px = n.sold ? n.sold.price : props.kind === "sell" ? n.price : null;
  // 賣出價和收盤差一成以上問一次，同一個價錢不再問
  if (px && close.value && Math.abs(px / close.value - 1) > 0.1 && v.sure !== px) {
    if (!(await ask(dialog, `成交價 ${price(px)} 和收盤價 ${price(close.value)} 差了一成以上，沒打錯嗎？`, { yes: "沒打錯", no: "回去改" }))) return;
    v.sure = px;
  }
  saving.value = true;
  const was = before.value, plan = preview.value;
  try {
    const r = await write(book, { kind: props.kind, stock: props.stock, h: h.value, v: n });
    if (r.taken) { // 別的分頁、別台剛登記過：改成問加買還是照券商改
      await book.reload();
      Object.assign(flow, { step: 2, twice: book.held(r.taken) || r.taken });
      return;
    }
    const fresh = await book.reload(r.id), now = book.rows.value.find((x) => x.id === r.id);
    const done = { kind: props.kind, stock: { ...props.stock, id: r.id }, before: was, after: fresh ? book.snap(now) : { ...plan.after, n: 0 }, values: n, sale: r.sale, undo: r.undo,
      offer: null, undone: false, note: "", at: Date.now() };
    delete drafts[keyOf(props.kind, id)];
    if (r.sale) noteCapital(r.sale.trade, false);
    if (more) { start({ kind: "have", step: 2, added: done }); return; }
    start({ done });
    if (r.sale) capitalOffer(r.sale).then((o) => { if (flow.done?.at === done.at) flow.done.offer = o; });
  } catch (e) {
    err.value = e.half ? e.message : failText(e);
    if (e.half || e.unsure || e.moved) await book.reload(h.value?.id);
  } finally { saving.value = false; }
}
</script>
