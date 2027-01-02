<!-- 一筆賣出：結果，和刪掉（記錯時） -->
<template>
  <div class="big num" :class="sign(roundIn(t.pnl, m))">{{ t.pnl == null ? "無法計算損益" : signedIn(t.pnl, m) }}</div>
  <div class="facts3">
    <div v-for="[name, value] in facts" :key="name" class="stat"><i>{{ name }}</i><b class="num">{{ value }}</b></div>
  </div>
  <p v-if="err" class="error" role="alert">{{ err }}</p>
  <div class="end"><NButton :loading="busy" @click="del">刪除這筆賣出</NButton></div>
</template>

<script setup>
import { computed, inject, ref } from "vue";
import { NButton, useDialog } from "naive-ui";
import { price, sign } from "../../api.js";
import { ask } from "../../ask.js";
import { isUs, moneyIn, roundIn, sharesText, signedIn } from "../../holdings.js";
import { day, label, nowText, unitOf } from "../../record.js";
import { failText, undoSale } from "../../sell.js";

const props = defineProps({ t: { type: Object, required: true } });
const emit = defineEmits(["close"]);
const book = inject("book"), say = inject("say"), askBack = inject("askBack"), dialog = useDialog();
const t = props.t, m = unitOf(t.stock_id), busy = ref(false), err = ref("");
const facts = computed(() => [["賣出日期", day(t.sold_on)], ["股數", sharesText(t.shares)], ...(isUs(t.stock_id) && !t.fees ? [] : [["手續費、證交稅", moneyIn(t.fees, m)]]), ["均價", price(t.cost)], ["成交價", price(t.price)], ["買進日期", day(t.bought_on)]]);
// 刪掉之後會放回幾股：寫在明細裡、後來又照券商改過的，持倉不會變
function back() {
  for (const h of book.rows.value.filter((x) => x.stock_id === t.stock_id)) {
    const entries = book.logs[h.id]?.entries || [], e = entries.find((x) => x.trade_id === t.id);
    if (!e) continue;
    try { return book.tryIt({ h, entries }, { kind: "drop", id: e.id }).h.shares - h.shares; } catch { return t.shares; }
  }
  return t.shares;
}
async function del() {
  const n = back();
  if (!(await ask(dialog, `確定刪除 ${label(t)} ${day(t.sold_on)} 的賣出紀錄？${n ? `${sharesText(n)}將加回持股。` : "之後已經調整過股數，持股不變。"}`, { yes: "刪除", danger: true }))) return;
  busy.value = true;
  err.value = "";
  try {
    const r = await undoSale(t);
    await book.reload(book.held({ stock_id: t.stock_id })?.id); // 明細也要重讀，下一筆的試算才會對
    const h = book.held({ stock_id: t.stock_id });
    say(`${r.text}${h ? `${label(h)} ${nowText(book.snap(h))}` : ""}`);
    emit("close");
    askBack(t);
  } catch (e) {
    err.value = failText(e, "刪除失敗");
    if (e.unsure) await book.reload();
  }
  busy.value = false;
}
</script>
