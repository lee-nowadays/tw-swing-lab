<!-- 記好了：變成多少、賺賠要不要算進本金、復原、再記一筆 -->
<template>
  <div class="top">
    <h3 tabindex="-1">{{ d.undone ? "已復原" : "已儲存" }}</h3>
    <NButton v-if="d.undo && !d.undone" :loading="d.busy" @click="undo">復原</NButton>
  </div>
  <p><b>{{ label(d.stock) }}</b>{{ d.undone ? "" : `　${doneText(d)}` }}</p>
  <NowBox v-if="box.rows.length" v-bind="box" />
  <p v-if="d.err" class="error" role="alert">{{ d.err }}</p>
  <div v-if="d.offer && !d.undone" class="less">
    <p>這筆{{ d.sale.pnl > 0 ? "獲利" : "虧損" }} {{ moneyIn(Math.abs(d.sale.pnl), m) }}，是否計入{{ capName(d.sale.market) }}？</p>
    <p class="num muted">{{ moneyIn(d.offer.from, m) }} → {{ moneyIn(d.offer.to, m) }}</p>
    <div class="opts"><NButton :loading="d.busy" @click="take">計入</NButton><NButton text type="primary" :disabled="d.busy" @click="d.offer = null">不計入</NButton></div>
  </div>
  <p v-if="d.note && !d.undone" class="muted" role="status">{{ d.note }}{{ d.late && settings.unsaved ? LATE : "" }}</p>
  <div class="end">
    <div class="two">
      <NButton :type="more || !closable ? 'primary' : 'default'" @click="$emit('again', more ? 'have' : '')">{{ more ? "新增下一檔" : "新增下一筆" }}</NButton>
      <NButton v-if="closable" :type="more ? 'default' : 'primary'" @click="$emit('close')">完成</NButton>
    </div>
  </div>
</template>

<script setup>
import { computed, inject } from "vue";
import { NButton } from "naive-ui";
import NowBox from "./NowBox.vue";
import { LATE, TAKING, capName, changeCapital, flow, noteCapital } from "../../flow.js";
import { moneyIn } from "../../holdings.js";
import { changes, doneText, label, nowRows, unitOf } from "../../record.js";
import { failText } from "../../sell.js";
import { settings } from "../../settings.js";

defineProps({ closable: { type: Boolean, default: false } });
defineEmits(["close", "again"]);
const book = inject("book"), askBack = inject("askBack");
const d = computed(() => flow.done);
const m = computed(() => unitOf(d.value.stock.stock_id));
const more = computed(() => d.value.kind === "have" && !d.value.undone); // 登記通常不只一檔
const now = computed(() => { const h = book.row(d.value.stock.id); return h ? book.snap(h) : d.value.before; }); // 賣光再復原的是新的一列，數字就是賣之前的
const box = computed(() => (d.value.undone ? { rows: nowRows(now.value) } : changes(d.value.kind, d.value.stock.stock_id, d.value.before, d.value.after, d.value.values, d.value.sale)));

// 正在做的記在 flow 裡：換頁再回來也不能再按一次（本金會加兩次）
async function run(fn, head) {
  const x = d.value;
  if (x.busy) return;
  x.busy = true;
  x.err = "";
  try { await fn(x); } catch (e) { x.err = failText(e, head); }
  x.busy = false;
}
const take = () => run(async (x) => {
  x.note = TAKING;
  const r = await changeCapital(x.sale.market, x.sale.pnl);
  x.note = r.text;
  x.late = r.late;
  if (r.ok) { x.offer = null; noteCapital(x.sale.trade, true); }
});
const undo = () => run(async (x) => {
  try { await x.undo(); x.undone = true; } finally { await book.reload(x.stock.id); }
  if (x.sale) askBack(x.sale.trade);
}, "復原失敗");
</script>
