<!-- 記一筆：發生什麼事 → 哪一檔 → 填數字 → 記好了。走到哪一步、打到一半的字都在 flow.js -->
<template>
  <div ref="root" class="rec" @click.capture="tooSoon">
    <RecordDone v-if="flow.done" :closable="closable" @close="$emit('close')" @again="again" />

    <!-- 第一步：發生什麼事 -->
    <template v-else-if="flow.step === 1">
      <div v-if="flow.stock" class="opts"><button type="button" class="opt" aria-pressed="true" :aria-label="`不選 ${label(flow.stock)}`" @click="flow.stock = null">{{ label(flow.stock) }}　✕</button></div>
      <h3 tabindex="-1">發生什麼事？</h3>
      <div v-for="(list, i) in [MAIN, OTHER]" :key="i" class="whats" :class="{ other: i }">
        <button v-for="k in kindsFor(list, { none, held: !!held })" :key="k" type="button" class="what" @click="pickKind(k)"><b>{{ ASK[k].name }}</b><span>{{ ASK[k].sub }}</span></button>
      </div>
    </template>

    <!-- 第二步：哪一檔 -->
    <template v-else-if="flow.step === 2">
      <!-- 連續登記：上一檔的結果留在這裡，記錯可以馬上復原 -->
      <div v-if="flow.added" class="top">
        <p role="status"><b>{{ flow.added.stock.stock_id }}</b> {{ sharesText(flow.added.after.shares) }}，加好了</p>
        <NButton text type="primary" :loading="flow.added.busy" @click="undoAdded">復原</NButton>
        <NButton v-if="closable" @click="$emit('close')">完成</NButton>
      </div>
      <Sofar v-else />
      <template v-if="flow.twice">
        <h3 tabindex="-1">{{ label(flow.twice) }} 已經登記 {{ sharesText(flow.twice.shares) }}，這次是：</h3>
        <div class="whats">
          <button type="button" class="what" @click="again2('buy')"><b>加買</b><span>股數加上去</span></button>
          <button type="button" class="what" @click="again2('match')"><b>改成券商的數字</b><span>股數換掉</span></button>
        </div>
      </template>
      <template v-else>
        <h3 tabindex="-1">{{ ASK[flow.kind].which }}</h3>
        <StockSearch v-if="canNew(flow.kind)" v-model="flow.q" :label="mine.length ? '找新的' : '股票'" :held="book.held" @pick="found" />
        <template v-if="mine.length && !flow.q">
          <p v-if="canNew(flow.kind)" class="sec">已經有的</p>
          <div class="picks">
            <button v-for="h in mine" :key="h.id" type="button" class="pick" :aria-pressed="h.id === flow.stock?.id" @click="take(h)"><b>{{ h.stock_id }}</b><span>{{ h.name || "　" }}</span></button>
          </div>
        </template>
      </template>
    </template>

    <!-- 第三步：填數字 -->
    <template v-else>
      <Sofar :trade="!!held && ['buy', 'sell'].includes(flow.kind)" cancel @cancel="cancel" />
      <h3 tabindex="-1" class="stockname">{{ label(flow.stock) }}</h3>
      <!-- 存到一半斷線，重讀也讀不到：表單先收著（字還在），有沒有存到的那句話不能跟著不見 -->
      <p v-if="flow.err && held && book.logErrs[held.id]" class="error" role="alert">{{ flow.err }}</p>
      <p v-if="held && book.logErrs[held.id]" class="error" role="alert">明細讀不到：{{ book.logErrs[held.id] }}　<NButton text type="primary" @click="book.loadLog(held.id)">再試一次</NButton></p>
      <Loading v-else-if="held && !book.logs[held.id]" />
      <RecordForm v-else :key="`${flow.kind}|${flow.stock.id}|${flow.stock.stock_id}`" :kind="flow.kind" :stock="flow.stock" />
    </template>
  </div>
</template>

<script setup>
import { computed, inject, nextTick, onMounted, ref, watch } from "vue";
import { NButton } from "naive-ui";
import Loading from "../Loading.vue";
import RecordDone from "./RecordDone.vue";
import RecordForm from "./RecordForm.vue";
import Sofar from "./Sofar.vue";
import StockSearch from "./StockSearch.vue";
import { carry, drafts, flow, keyOf, start } from "../../flow.js";
import { failText } from "../../sell.js";
import { ASK, MAIN, OTHER, canNew, kindsFor, label, same } from "../../record.js";
import { sharesText } from "../../holdings.js";
import { market, only } from "../../market.js";

const props = defineProps({ closable: { type: Boolean, default: false } }); // 在手機的面板裡：有「完成」可以關
const emit = defineEmits(["close", "moved"]);
const book = inject("book"), say = inject("say");
const root = ref(null);
const none = computed(() => !book.rows.value.length);
const held = computed(() => book.held(flow.stock));
// 現在看的那一邊排前面，另一邊的也選得到
const mine = computed(() => (flow.kind === "have" ? [] : [...only(book.rows.value, market.cur), ...only(book.rows.value, market.us ? "tw" : "us")]));
const begin = () => start(none.value ? { kind: "have", step: 2 } : {});
const go = (step, x = {}) => { flow.trail.push(flow.step); Object.assign(flow, x, { step, twice: null }); };

function pickKind(kind) {
  const keep = flow.stock && (held.value || canNew(kind));
  go(keep ? 3 : 2, { kind, stock: keep ? flow.stock : null });
}
const take = (stock, kind = flow.kind) => go(3, { stock, kind, q: "", added: null });
// 從搜尋點到的：要登記、但已經登記過，就問是加買還是照券商改
function found(s) {
  const h = book.held(s);
  if (h && flow.kind === "have") flow.twice = h; else take(h || s);
}
function again2(kind) {
  const h = flow.twice;
  carry(flow.kind, kind, flow.stock, h);
  take(h, kind);
}
function cancel() {
  delete drafts[keyOf(flow.kind, flow.stock)];
  begin();
  emit("close");
}
// 再記一筆：同一檔先帶著（補記好幾筆不用每次重找），按 ✕ 就換別檔
function again(kind) {
  const h = !flow.done.undone && book.row(flow.done.stock.id);
  start(kind || none.value ? { kind: kind || "have", step: 2 } : h ? { stock: h } : {});
}
async function undoAdded() {
  const x = flow.added;
  if (x.busy) return;
  x.busy = true;
  try { await x.undo(); if (flow.added?.at === x.at) flow.added = null; say("復原了"); } catch (e) { say(failText(e, "沒復原成功")); }
  await book.reload();
  x.busy = false;
}

// 剛換畫面時的第二下不算（連點兩下「記下來」不會按到下一頁的按鈕）；鍵盤按的不受影響
// 正在存的時候整塊都不能按，不然存好會跳到別的地方
let drawnAt = 0;
function tooSoon(e) { if ((flow.saving || (e.detail && Date.now() - drawnAt < 400)) && e.target.closest("button")) { e.stopPropagation(); e.preventDefault(); } }
// 換一步：捲回最上面，游標放到第一個要填的地方，沒有就放在標題
const screen = computed(() => [!!flow.done, flow.step, flow.kind, !!flow.twice, flow.stock?.stock_id].join("|"));
// 手機選哪一檔時，已經有的就在下面，不要一打開就跳鍵盤蓋住
function focus() {
  const all = props.closable && flow.step === 2 && mine.value.length ? [] : [...(root.value?.querySelectorAll("[data-first] input") || [])];
  (all.find((x) => !x.value) || all[0] || root.value?.querySelector("h3"))?.focus({ preventScroll: true });
}
watch(screen, async () => { drawnAt = Date.now(); await nextTick(); emit("moved"); focus(); });
onMounted(() => { if (props.closable) nextTick(focus); });
// 剛記好的結果，之後在別的地方又改過：數字不對了就收掉
watch(book.rows, () => {
  const old = (x) => !x.busy && !x.undone && !same(book.snap(book.row(x.stock.id)), x.after);
  if (flow.done && old(flow.done)) begin();
  if (flow.added && old(flow.added)) flow.added = null;
});
// 別的地方移出、賣光了這一檔：回到第一步
watch(held, (h) => { if (!h && !flow.done && flow.step === 3 && !canNew(flow.kind)) begin(); });
</script>
