<!-- 一檔持倉點開之後的明細（使用者 12/22：只要明細和加總，點下去往下展開，每一筆可以各自調整） -->
<template>
  <div class="hl" @click.stop>
    <Loading v-if="loading" />
    <template v-else>
      <div class="rows">
        <div v-for="e in shown" :key="e.id ?? 'virtual'" class="erow" :class="{ editing: editId === (e.id ?? 'virtual') }">
          <template v-if="editId !== (e.id ?? 'virtual')">
            <span class="d">{{ shortDay(e.date) }}</span>
            <span class="k">{{ kindName(e.kind) }}</span>
            <span class="n num">{{ amountText(e) }}</span>
            <span class="c num muted">{{ e.after_cost != null ? `成本 ${price(e.after_cost)}` : "" }}</span>
            <span class="a">
              <NButton v-if="e.kind !== 'sell'" quaternary size="small" class="eb" :aria-label="`改 ${shortDay(e.date)} ${kindName(e.kind)}`" @click="startEdit(e)"><Icon name="edit" /></NButton>
            </span>
          </template>
          <div v-else class="edit">
            <strong class="k">{{ kindName(e.kind) }}</strong>
            <NDatePicker v-model:formatted-value="draft.date" value-format="yyyy-MM-dd" type="date" :is-date-disabled="future" :input-readonly="true" size="small" />
            <NInputNumber v-if="needs(e.kind).shares" v-model:value="draft.shares" :show-button="false" :min="1" :precision="0" size="small" placeholder="股數"
              :input-props="{ inputmode: 'numeric', 'aria-label': '股數' }"><template #suffix>股</template></NInputNumber>
            <NInputNumber v-if="needs(e.kind).price" v-model:value="draft.price" :show-button="false" :min="0" size="small" :placeholder="priceHint(e.kind)"
              :input-props="{ inputmode: 'decimal', 'aria-label': '價格' }"><template #suffix>{{ unit }}</template></NInputNumber>
            <NInputNumber v-if="needs(e.kind).amount" v-model:value="draft.amount" :show-button="false" :min="0" size="small" placeholder="配息金額"
              :input-props="{ inputmode: 'numeric', 'aria-label': '金額' }" />
            <span class="btns">
              <NButton type="primary" size="small" :loading="saving" @click="saveEdit(e)">存</NButton>
              <NButton size="small" @click="editId = null">取消</NButton>
              <!-- 刪只在改的時候出現，不會跟「改」擠在一起按錯（驗收 7） -->
              <NButton v-if="e.kind !== 'open' && !e.virtual" size="small" quaternary class="delbtn" @click="del(e)">刪掉這筆</NButton>
            </span>
          </div>
        </div>
      </div>
      <p v-if="sum && !sum.cost_known" class="warn">有轉入沒填價格，加一筆「調整成本」填券商上的成本均價，平均成本就會對。</p>

      <!-- 加一筆 -->
      <div class="add">
        <NSelect v-model:value="entry.kind" :options="ENTRY_OPTIONS" size="small" class="kindsel" aria-label="明細種類" />
        <NDatePicker v-model:formatted-value="entry.date" value-format="yyyy-MM-dd" type="date" :is-date-disabled="future" :input-readonly="true" size="small" />
        <NInputNumber v-if="needs(entry.kind).shares" v-model:value="entry.shares" :show-button="false" :min="1" :precision="0" size="small" placeholder="股數"
          :input-props="{ inputmode: 'numeric', 'aria-label': '股數' }"><template #suffix>股</template></NInputNumber>
        <NInputNumber v-if="needs(entry.kind).price" v-model:value="entry.price" :show-button="false" :min="0" size="small" :placeholder="priceHint(entry.kind)"
          :input-props="{ inputmode: 'decimal', 'aria-label': '價格' }"><template #suffix>{{ unit }}</template></NInputNumber>
        <NInputNumber v-if="needs(entry.kind).amount" v-model:value="entry.amount" :show-button="false" :min="0" size="small" placeholder="配息金額"
          :input-props="{ inputmode: 'numeric', 'aria-label': '金額' }" />
        <NButton secondary type="primary" size="small" :loading="saving" @click="add">加一筆</NButton>
      </div>
      <p class="muted help">{{ HELP[entry.kind] }}</p>

      <!-- 停損價（12/23 審查：以前一律存成空的，停損那行永遠不出現）：自己設，網站只寫有沒有碰到，不叫你賣 -->
      <div v-if="!isUs(holding.stock_id)" class="stop">
        <NInputNumber v-model:value="stopDraft" :show-button="false" :min="0" size="small" clearable placeholder="停損價（自己設，可空白）"
          :input-props="{ inputmode: 'decimal', 'aria-label': '停損價' }"><template #suffix>元</template></NInputNumber>
        <NButton size="small" secondary :loading="saving" :disabled="stopDraft === (holding.stop ?? null)" @click="saveStop">存停損價</NButton>
      </div>
      <p v-if="!isUs(holding.stock_id)" class="muted help">停損價是你自己定的價位。網站只在「今天」頁寫收盤有沒有碰到，不會叫你賣；除息時會跟著調。</p>

      <!-- 賣出、移出 -->
      <div class="foot">
        <NButton size="small" secondary @click="sellOpen = !sellOpen">{{ sellOpen ? "收起賣出" : "記下賣出" }}</NButton>
        <NButton size="small" text class="rm" @click="remove">移出這檔（登記錯時用）</NButton>
      </div>
      <div v-if="sellOpen" class="sell">
        <NInputNumber v-model:value="sell.shares" :show-button="false" :min="1" :max="holding.shares" :precision="0" size="small"
          :placeholder="`賣幾股（最多 ${money(holding.shares)}）`" :input-props="{ inputmode: 'numeric', 'aria-label': '賣了幾股' }"><template #suffix>股</template></NInputNumber>
        <NInputNumber v-model:value="sell.price" :show-button="false" :min="0" size="small" placeholder="成交價"
          :input-props="{ inputmode: 'decimal', 'aria-label': '成交價' }" />
        <NDatePicker v-model:formatted-value="sell.sold_on" value-format="yyyy-MM-dd" type="date" :is-date-disabled="future" :input-readonly="true" size="small" />
        <NButton size="small" @click="sell.shares = holding.shares">全部</NButton>
        <NButton v-if="holding.close" size="small" @click="sell.price = holding.close">用收盤 {{ price(holding.close) }}</NButton>
        <NButton type="primary" size="small" :loading="saving" :disabled="!(sell.shares > 0) || !(sell.price > 0)" @click="doSell">記下</NButton>
      </div>
      <p v-if="err" class="error small">{{ err }}</p>
    </template>
  </div>
</template>

<script setup>
import Icon from "./Icon.vue";
import { computed, onMounted, ref } from "vue";
import { NButton, NDatePicker, NInputNumber, NSelect, useDialog } from "naive-ui";
import Loading from "./Loading.vue";
import { ask } from "../ask.js";
import { api, money, price } from "../api.js";
import { shortDay, ymdLocal } from "../dates.js";
import { isUs } from "../holdings.js";
import { recordSale } from "../sell.js";
import { todayTaipei } from "../when.js";

const props = defineProps({ holding: { type: Object, required: true } });
const emit = defineEmits(["changed", "sold", "removed"]);
const dialog = useDialog();

const ENTRY_KINDS = [["cost_adjust", "調整成本"], ["buy", "買進"], ["transfer_in", "轉入（從別家券商）"], ["stock_dividend", "配股"],
  ["split", "分割（多出來的股數）"], ["cash_dividend", "配息（只記錄）"]];
const ENTRY_OPTIONS = ENTRY_KINDS.map(([value, label]) => ({ value, label }));
const KIND_NAME = { open: "開帳", sell: "賣出", ...Object.fromEntries(ENTRY_KINDS) };
const HELP = {
  cost_adjust: "從這天起平均成本改成你填的每股成本，股數不變。轉倉後照新券商的成本均價填。",
  buy: "又買了一些：股數加上去，成本照這次的價格平均。",
  transfer_in: "從別家券商轉進來的股數。不知道當時買價可以空白，再加一筆「調整成本」。",
  stock_dividend: "配股：股數變多，總成本不變。",
  split: "分割：填多出來的股數（1 股分成 4 股、1,000 股就填 3000）。",
  cash_dividend: "配息只記下來，不改成本。",
};
const kindName = (k) => KIND_NAME[k] || k;
const unit = computed(() => (isUs(props.holding.stock_id) ? "美元" : "元"));
const needs = (k) => ({ shares: !["cost_adjust", "cash_dividend"].includes(k), price: ["open", "cost_adjust", "buy", "transfer_in"].includes(k),
  amount: k === "cash_dividend" });
const priceHint = (k) => (k === "cost_adjust" ? "調整後每股成本" : k === "transfer_in" ? "每股成本（可空白）" : "每股價格");
const future = (ts) => ymdLocal(ts) > todayTaipei();
const amountText = (e) => {
  if (e.kind === "cash_dividend") return `NT$${money(e.amount)}`;
  if (e.kind === "cost_adjust") return `改成 ${price(e.price)}`;
  const n = `${e.kind === "sell" ? "−" : "+"}${money(e.shares)} 股`;
  return e.price != null ? `${n} @ ${price(e.price)}` : n;
};

const loading = ref(true);
const saving = ref(false);
const err = ref("");
const entries = ref([]);
const sum = ref(null);
// 還沒有明細：先把現在登記的股數和成本當成一筆「開帳」顯示，改它就是直接改登記的數字
const shown = computed(() => (entries.value.length ? entries.value : [{
  id: null, virtual: true, kind: "open", date: props.holding.bought_on || props.holding.created_on || todayTaipei(),
  shares: props.holding.shares, price: props.holding.cost, after_cost: props.holding.cost }]));
async function fetchEntries() {
  try { const r = await api.get(`/holdings/${props.holding.id}/entries`); entries.value = r.entries; sum.value = r.summary; }
  catch (e) { err.value = e.message; }
  loading.value = false;
}
onMounted(fetchEntries);
async function done(r) {
  if (r) { entries.value = r.entries; sum.value = r.summary; }
  emit("changed");
}

const editId = ref(null);
const draft = ref({});
function startEdit(e) {
  editId.value = e.id ?? "virtual";
  draft.value = { date: String(e.date || todayTaipei()).slice(0, 10), shares: e.shares ?? null, price: e.price ?? null, amount: e.amount ?? null, fee: e.fee ?? null, note: e.note ?? null };
}
async function run(fn) {
  saving.value = true; err.value = "";
  try { await fn(); } catch (e) { err.value = `沒存成功：${e.message}`; }
  saving.value = false;
}
const saveEdit = (e) => run(async () => {
  if (e.virtual) {
    const h = props.holding;
    if (!(draft.value.shares > 0)) throw new Error("股數要大於 0");
    await api.put(`/holdings/${h.id}`, { stock_id: h.stock_id, shares: draft.value.shares, cost: draft.value.price ?? null,
      bought_on: draft.value.date || null, stop: h.stop ?? null, note: h.note || "" });
    editId.value = null;
    await done(null);
    return;
  }
  const r = await api.put(`/holdings/${props.holding.id}/entries/${e.id}`, draft.value);
  editId.value = null;
  await done(r);
});
const stopDraft = ref(props.holding.stop ?? null);
const saveStop = () => run(async () => {
  const h = props.holding;
  await api.put(`/holdings/${h.id}`, { stock_id: h.stock_id, shares: h.shares, cost: h.cost ?? null,
    bought_on: h.bought_on || null, stop: stopDraft.value ?? null, note: h.note || "" });
  emit("changed");
});
const newEntry = () => ({ kind: "cost_adjust", date: todayTaipei(), shares: null, price: null, amount: null });
const entry = ref(newEntry());
const add = () => run(async () => {
  const body = { ...entry.value };
  for (const k of ["shares", "price", "amount"]) if (!needs(body.kind)[k] || body[k] === "") body[k] = null;
  const r = await api.post(`/holdings/${props.holding.id}/entries`, body);
  entry.value = newEntry();
  await done(r);
});
async function del(e) {
  if (!(await ask(dialog, `刪掉 ${shortDay(e.date)} 這筆「${kindName(e.kind)}」？股數和成本會照剩下的明細重算。`, { yes: "刪掉", danger: true }))) return;
  await run(async () => done(await api.del(`/holdings/${props.holding.id}/entries/${e.id}`)));
}

const sellOpen = ref(false);
const sell = ref({ shares: null, price: null, sold_on: todayTaipei() });
async function doSell() {
  const close = props.holding.close;
  if (close && Math.abs(sell.value.price / close - 1) > 0.1
    && !(await ask(dialog, `成交價 ${sell.value.price} 和最近收盤價 ${close} 差了一成以上，確定沒打錯？`, { yes: "沒打錯，記下來" }))) return;
  await run(async () => {
    const r = await recordSale({ holdingId: props.holding.id, stockId: props.holding.stock_id, shares: sell.value.shares,
      price: sell.value.price, soldOn: sell.value.sold_on });
    sellOpen.value = false;
    emit("sold", r);
  });
}
async function remove() {
  const h = props.holding;
  if (!(await ask(dialog, `把 ${h.stock_id} ${h.name || ""}和它的明細移出持倉？只在登記錯的時候用，不會記賺賠。`, { yes: "移出", danger: true }))) return;
  await run(async () => { await api.del(`/holdings/${h.id}`); emit("removed"); });
}
</script>

<style scoped>
.hl { display: grid; gap: 10px; padding: 10px 0 4px; cursor: default; }
.rows { display: grid; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.eb { min-width: 40px; height: 32px; }
.delbtn { margin-left: auto; }
.erow { display: grid; grid-template-columns: 3.6em 1fr auto auto 44px; gap: 8px; align-items: center; min-height: 44px; padding: 6px 10px;
  border-bottom: 1px solid var(--line); font-size: var(--fs-small); }
.erow:last-child { border-bottom: 0; }
.erow.editing { display: block; background: var(--card-2); }
.erow .d { color: var(--muted); }
.erow .a { display: flex; gap: 10px; justify-content: flex-end; }
/* 欄位不拉滿整列（設計審查 r12-5）：每格最寬 190px，按鈕至少 36×44 */
.edit { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 190px)); gap: 8px; align-items: center; }
.edit .btns { display: flex; gap: 8px; grid-column: 1 / -1; }
.edit .btns :deep(.n-button) { min-height: 36px; min-width: 44px; }
.delbtn { color: var(--muted); }
.rm { color: var(--muted); }
.stop { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
.add { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 190px)); gap: 8px; align-items: center; }
.help { margin: 0; font-size: var(--fs-small); }
.foot { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; }
.sell { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; align-items: center; }
.warn { color: var(--warn); margin: 0; font-size: var(--fs-small); }
.small { font-size: var(--fs-small); margin: 0; }
@media (max-width: 480px) {
  .erow { grid-template-columns: 3em 1fr auto auto; gap: 6px; }
  .erow .c { display: none; }
}
</style>
