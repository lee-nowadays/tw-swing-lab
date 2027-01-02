<!-- 改一筆明細、刪一筆明細（賣出的不在這裡改） -->
<template>
  <form class="rec" novalidate @submit.prevent="save">
    <div class="fields">
      <NumField v-if="has.shares" v-model="v.shares" :label="ASK[x.kind]?.shares || '股數'" int :min="split ? base + 1 : 1" :must="must(v.shares)" />
      <NumField v-if="has.price" v-model="v.price" :label="`${x.kind === 'buy' ? '成交價' : '均價'}${usd}`" :must="blank ? '' : must(v.price)" :placeholder="blank ? '選填' : ''" />
      <NumField v-if="x.kind === 'cash_dividend'" v-model="v.amount" class="full" :label="`${ASK.cash_dividend.amount}${usd}`" :min="0.01" :must="must(v.amount)" />
    </div>
    <DateField v-model="v.date" label="日期" :must="must(v.date)" />
    <NowBox v-bind="box" aria-live="polite" />
    <div class="end">
      <p v-if="err" class="error" role="alert">{{ err }}</p>
      <NButton type="primary" block attr-type="submit" :loading="busy">儲存</NButton>
      <div class="line">
        <!-- 原本登記的那筆不能單獨刪，要整檔移出 -->
        <NButton v-if="x.kind === 'open'" text class="quiet grow" @click="$emit('remove', x.h)">刪除持股</NButton>
        <NButton v-else text class="quiet grow" @click="del">刪除這筆</NButton>
        <NButton text type="primary" @click="$emit('close')">取消</NButton>
      </div>
    </div>
  </form>
</template>

<script setup>
import { computed, inject, reactive, ref } from "vue";
import { NButton, useDialog } from "naive-ui";
import DateField from "../DateField.vue";
import NumField from "../NumField.vue";
import NowBox from "./NowBox.vue";
import { ask } from "../../ask.js";
import { isUs } from "../../holdings.js";
import { dayOf, scaledText } from "../../ledger.js";
import { ASK, changes, day, dividendRows, label, nowRows, nowText, same } from "../../record.js";
import { buyProblem, delEntry, failText, putEntry } from "../../sell.js";

const props = defineProps({ x: { type: Object, required: true } });
const emit = defineEmits(["close", "remove"]);
const book = inject("book"), say = inject("say"), dialog = useDialog();
const x = props.x, h = x.h, usd = isUs(h.stock_id) ? "（美元）" : "";
const split = x.kind === "split", base = x.after_shares - x.shares; // 分割存的是多出來的，給人看的是分割後一共
const has = { shares: !["cost_adjust", "cash_dividend"].includes(x.kind), price: !["stock_dividend", "split", "cash_dividend"].includes(x.kind) };
const blank = ["open", "transfer_in"].includes(x.kind);
// 關掉就不要了：下次打開一定是現在存的數字
const v = reactive({ shares: (split ? x.after_shares : x.shares) ?? null, price: x.price ?? null, amount: x.amount ?? null, date: dayOf(x.date) || null });
const tried = ref(false), busy = ref(false), err = ref("");
const must = (y) => (tried.value && y == null ? "必填" : "");
const ok = (y) => y != null && y !== "" && !Number.isNaN(y);
const ready = computed(() => (!has.shares || ok(v.shares)) && (!has.price || ok(v.price) || (blank && v.price == null)) && (x.kind !== "cash_dividend" || ok(v.amount)) && ok(v.date));
const moved = () => x.kind === "buy" && (v.shares !== x.shares || v.price !== x.price); // 買進改了股數或價錢：手續費跟著重估
const body = () => ({ date: v.date, shares: split ? v.shares - base : v.shares, price: v.price, amount: v.amount, fee: moved() ? null : x.fee ?? null, note: x.note ?? null });
const before = book.snap(h), was = book.logs[h.id].entries; // was：存到一半斷線、明細重讀不到時還有得算
const preview = computed(() => {
  if (!ready.value) return null;
  try { const r = book.tryIt({ h, entries: book.logs[h.id]?.entries || was }, { kind: "edit", id: x.id, body: body() }); return { shares: r.h.shares, cost: r.h.cost, dividends: r.dividends, scaled: r.scaled }; } catch (e) { return { error: e.message }; }
});
const box = computed(() => {
  const p = preview.value, cash = x.kind === "cash_dividend";
  if (p?.error) return { notes: [{ text: p.error, warn: true }] };
  if (p?.scaled?.length) { const y = changes("edit", h.stock_id, before, p, {}); return { ...y, notes: [...y.notes, { text: scaledText(p.scaled) }] }; }
  return p ? changes(cash ? x.kind : "edit", h.stock_id, before, p, {}) : { rows: cash ? dividendRows(h.stock_id, before) : nowRows(before) };
});
async function run(fn, text, head) {
  if (busy.value) return;
  busy.value = true;
  err.value = "";
  try {
    book.takeLog(h.id, await fn());
    await book.reload();
    const now = book.snap(book.held(h));
    say(`${text}：${label(h)} ${nowText(now)}${x.kind !== "cash_dividend" && same(before, now) ? "，股數、均價不變" : ""}`);
    emit("close");
  } catch (e) {
    err.value = failText(e, head);
    if (e.unsure) await book.reload(h.id);
  }
  busy.value = false;
}
function save() {
  tried.value = true;
  if (!ready.value) return;
  if (preview.value.error) { err.value = `尚未儲存：${preview.value.error}`; return; }
  if (x.kind === "buy" && buyProblem(v)) return;
  run(() => putEntry(h.id, x.id, body()), "已修改");
}
async function del() {
  if (!(await ask(dialog, `確定刪除 ${day(x.date)} 的「${x.name}」紀錄？${x.kind === "cash_dividend" ? "" : "股數和均價會重新計算。"}`, { yes: "刪除", danger: true }))) return;
  run(() => delEntry(h.id, x.id), "已刪除", "刪除失敗");
}
</script>
