<!-- 一檔的面板：數字、記一筆、停損價、一筆一筆的明細 -->
<template>
  <p v-for="t in notes" :key="t" class="warn">{{ t }}</p>
  <div class="facts3">
    <div class="stat"><i>股數</i><b class="num">{{ sharesText(h.shares) }}</b></div>
    <div class="stat"><i>均價</i><b class="num">{{ costText(h) }}</b></div>
    <div class="stat"><i>{{ h.close_date ? `${shortDay(h.close_date)} ` : "" }}收盤</i><b class="num">{{ price(h.close) }}</b></div>
    <div class="stat"><i>市值</i><b class="num">{{ a.valueText }}</b></div>
    <div class="stat"><i>成本</i><b class="num">{{ a.costText }}</b></div>
    <div class="stat"><i>賺賠</i><b :class="sign(a.ret)"><span class="num">{{ a.pnl == null ? "—" : signedMoney(a.pnl, a.m) }}</span> <span v-if="a.ret != null" class="num">{{ pct(a.ret) }}</span></b></div>
  </div>
  <div class="three">
    <NButton @click="$emit('record', 'buy')">買了</NButton><NButton @click="$emit('record', 'sell')">賣了</NButton><NButton @click="$emit('record', null)">記別的</NButton>
  </div>

  <!-- 停損價：自己設，網站只寫有沒有碰到，不叫你賣 -->
  <template v-if="!isUs(h.stock_id)">
    <form v-if="editing" class="stopform" novalidate @submit.prevent="saveStop">
      <NumField ref="stopEl" v-model="drafts[key].stop" label="停損價（只是提醒，不會自動賣）" unit="元" :min="0.01" :must="tried ? '要填' : ''" placeholder="例如 35" />
      <p v-if="err" class="error" role="alert">{{ err }}</p>
      <div class="opts"><NButton type="primary" attr-type="submit" :loading="busy">存</NButton><NButton text type="primary" @click="edit(false)">取消</NButton></div>
    </form>
    <div v-else class="line">
      <span class="grow"><span class="muted">停損價　</span><b v-if="h.stop != null" class="num">{{ price(h.stop) }}</b><template v-else>沒設</template></span>
      <NButton text type="primary" @click="edit(true)">{{ h.stop == null ? "設定" : "改" }}</NButton>
      <NButton v-if="h.stop != null" text type="primary" @click="$emit('stop', h, null)">清掉</NButton>
    </div>
  </template>

  <div class="line"><h2>明細</h2><span v-if="now.dividends > 0" class="muted">已領配息 <b class="num">{{ moneyIn(now.dividends, a.m) }}</b></span></div>
  <p v-if="book.logErrs[h.id]" class="error" role="alert">明細讀不到：{{ book.logErrs[h.id] }}　<NButton text type="primary" @click="book.loadLog(h.id)">再試一次</NButton></p>
  <Loading v-else-if="!book.logs[h.id]" />
  <div v-if="list.length" class="logs"><LogRow v-for="x in list" :key="x.key" :x="x" in-stock @click="$emit('open', x)" /></div>

  <div class="line">
    <RouterLink v-if="!isUs(h.stock_id)" :to="`/stock/${h.stock_id}`" class="grow"><Icon name="chart" /> 看走勢</RouterLink><span v-else class="grow" />
    <NButton text class="quiet" @click="$emit('remove', h)">登記錯了，移出這檔</NButton>
  </div>
</template>

<script setup>
import { computed, inject, nextTick, ref } from "vue";
import { RouterLink } from "vue-router";
import { NButton } from "naive-ui";
import Icon from "../Icon.vue";
import Loading from "../Loading.vue";
import NumField from "../NumField.vue";
import LogRow from "./LogRow.vue";
import { pct, price, sign } from "../../api.js";
import { shortDay } from "../../dates.js";
import { drafts, keyOf } from "../../flow.js";
import { isUs, moneyIn, sharesText, signedMoney } from "../../holdings.js";
import { costText, records, stockLine } from "../../record.js";
import { failText } from "../../sell.js";
import { settings } from "../../settings.js";

const props = defineProps({ h: { type: Object, required: true }, notes: { type: Array, default: () => [] }, setStop: { type: Function, required: true } });
defineEmits(["record", "stop", "open", "remove"]);
const book = inject("book");
const a = computed(() => stockLine(props.h, settings.fee_discount));
const now = computed(() => book.snap(props.h));
const list = computed(() => records([props.h], book.logs, book.trades.value.filter((t) => t.stock_id === props.h.stock_id)));

// 停損價：填到一半的收在 drafts，關掉再回來還在
const key = keyOf("stop", props.h.stock_id), stopEl = ref(null), tried = ref(false), busy = ref(false), err = ref("");
const editing = computed(() => !!drafts[key]);
async function edit(on) {
  err.value = "";
  tried.value = false;
  if (on) { drafts[key] = { stop: props.h.stop ?? null }; await nextTick(); stopEl.value?.focus(); } else delete drafts[key];
}
async function saveStop() {
  tried.value = true;
  const x = drafts[key].stop;
  if (busy.value || x == null || Number.isNaN(x)) return;
  busy.value = true;
  try { await props.setStop(props.h, x); } catch (e) { err.value = failText(e); }
  busy.value = false;
}
defineExpose({ edit });
</script>
