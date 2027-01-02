<!-- 一檔的面板：數字、記一筆、停損價、一筆一筆的明細（配息、賣出另外列在下面） -->
<template>
  <p v-for="t in notes" :key="t" class="warn">{{ t }}</p>
  <!-- 照他的券商 App：右上股數和均價、一行總賺賠、幾格金額（使用者 12/27） -->
  <div class="sum">
    <p class="num"><span>{{ sharesText(h.shares) }}</span><span>均價 {{ costText(h) }}</span></p>
    <p class="total"><span>{{ us ? "賺賠" : "扣費用後賺賠" }}</span><b class="num" :class="sign(a.ret)">{{ a.pnl == null ? "—" : signedMoney(a.pnl, a.m) }}<template v-if="a.ret != null"> （{{ pct(a.ret) }}）</template></b></p>
    <dl class="cells">
      <div><dt>市值</dt><dd class="num">{{ a.value == null ? "—" : moneyIn(a.value, us ? a.m : "") }}</dd></div>
      <div><dt>成本</dt><dd class="num">{{ a.costAmt == null ? "—" : moneyIn(a.costAmt, us ? a.m : "") }}</dd></div>
      <div><dt>{{ h.close_date ? `${nearDay(h.close_date)} ` : "" }}收盤</dt><dd class="num">{{ price(h.close) }}</dd></div>
    </dl>
  </div>
  <div class="three">
    <NButton @click="$emit('record', 'buy')">買了</NButton><NButton @click="$emit('record', 'sell')">賣了</NButton><NButton @click="$emit('record', null)">記其他</NButton>
  </div>

  <!-- 停損價：自己設，網站只寫有沒有碰到，不叫你賣 -->
  <template v-if="!isUs(h.stock_id)">
    <form v-if="editing" class="stopform" novalidate @submit.prevent="saveStop">
      <NumField ref="stopEl" v-model="drafts[key].stop" label="停損價（只是提醒，不會自動賣）" unit="元" :min="0.01" :must="tried ? '要填' : ''" placeholder="例如 35" />
      <p v-if="err" class="error" role="alert">{{ err }}</p>
      <div class="opts"><NButton type="primary" attr-type="submit" :loading="busy">儲存</NButton><NButton text type="primary" @click="edit(false)">取消</NButton></div>
    </form>
    <div v-else class="line">
      <span class="grow"><span class="muted">停損價　</span><b v-if="h.stop != null" class="num">{{ price(h.stop) }}</b><template v-else>沒設</template></span>
      <NButton text type="primary" @click="edit(true)">{{ h.stop == null ? "設定" : "改" }}</NButton>
      <NButton v-if="h.stop != null" text type="primary" @click="$emit('stop', h, null)">清掉</NButton>
    </div>
  </template>

  <p v-if="book.logErrs[h.id]" class="error" role="alert">明細讀不到：{{ book.logErrs[h.id] }}　<NButton text type="primary" @click="book.loadLog(h.id)">再試一次</NButton></p>
  <Loading v-else-if="!book.logs[h.id]" />
  <div v-if="lots.rows.length" class="lots">
    <div class="lot head" aria-hidden="true"><span>買進日期</span><span>股數</span><span>成交價</span><span>賺賠</span><span>報酬率</span></div>
    <button v-for="r in lots.rows" :key="r.x.key" type="button" class="lot num" @click="$emit('open', r.x)">
      <span>{{ r.day }}<i v-if="r.name">{{ r.name }}</i></span><span>{{ r.shares }}</span><span>{{ r.price }}</span><span :class="sign(r.ret)">{{ r.pnl == null ? "—" : signedMoney(r.pnl, "") }}</span><span :class="sign(r.ret)">{{ r.ret == null ? "—" : pct(r.ret) }}</span>
    </button>
  </div>
  <div v-if="lots.rest.length" class="logs"><LogRow v-for="x in lots.rest" :key="x.key" :x="x" in-stock @click="$emit('open', x)" /></div>

  <div class="line">
    <RouterLink :to="stockLink(h.stock_id)" class="grow"><Icon name="chart" /> 看走勢</RouterLink>
    <NButton text class="quiet" @click="$emit('remove', h)">刪除這檔</NButton>
  </div>
</template>

<script setup>
import { computed, inject, nextTick, ref } from "vue";
import { RouterLink } from "vue-router";
import { NButton } from "naive-ui";
import Icon from "../Icon.vue";
import { stockLink } from "../../market.js";
import Loading from "../Loading.vue";
import NumField from "../NumField.vue";
import LogRow from "./LogRow.vue";
import { pct, price, sign } from "../../api.js";
import { nearDay } from "../../dates.js";
import { drafts, keyOf } from "../../flow.js";
import { isUs, moneyIn, sharesText, signedMoney } from "../../holdings.js";
import { costText, lotRows, records, stockLine } from "../../record.js";
import { failText } from "../../sell.js";
import { settings } from "../../settings.js";

const props = defineProps({ h: { type: Object, required: true }, notes: { type: Array, default: () => [] }, setStop: { type: Function, required: true } });
defineEmits(["record", "stop", "open", "remove"]);
const book = inject("book");
const a = computed(() => stockLine(props.h, settings.fee_discount));
const us = isUs(props.h.stock_id);
const list = computed(() => records([props.h], book.logs, book.trades.value.filter((t) => t.stock_id === props.h.stock_id)));
const lots = computed(() => lotRows(props.h, list.value, settings.fee_discount));

// 停損價：填到一半的收在 drafts，關掉再回來還在
const key = keyOf("stop", props.h), stopEl = ref(null), tried = ref(false), busy = ref(false), err = ref("");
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
