<!-- 一檔持倉點開之後（使用者 12/24：操作卡手）：最常做的放最上面，一次只開一種表單；下面是一筆一筆的明細 -->
<template>
  <div class="hl" @click.stop>
    <NTabs v-model:value="mode" type="segment" size="small" class="modes" aria-label="要做什麼" @update:value="clear">
      <NTab name="match">改股數均價</NTab>
      <NTab name="buy">加買</NTab>
      <NTab name="sell">賣出</NTab>
      <NTab name="other">其他</NTab>
    </NTabs>

    <!-- 改成和券商一樣：填股數和均價，不用選種類 -->
    <form v-if="mode === 'match'" class="box" @submit.prevent="saveMatch">
      <div class="fields">
        <NumField v-model="m.shares" label="股數" unit="股" int :min="1" />
        <NumField v-model="m.cost" label="均價" :unit="unit" />
        <DateField v-if="ready && !entries.length" v-model="m.bought_on" label="買進日期" />
      </div>
      <div class="go"><NButton type="primary" attr-type="submit" :loading="saving" :disabled="!ready">存</NButton></div>
    </form>

    <form v-else-if="mode === 'buy'" class="box" @submit.prevent="addEntry('buy', buy)">
      <div class="fields">
        <NumField v-model="buy.shares" label="買了幾股" unit="股" int :min="1" />
        <NumField v-model="buy.price" label="成交價" :unit="unit" />
        <DateField v-model="buy.date" label="買進日期" />
      </div>
      <div class="go"><NButton type="primary" attr-type="submit" :loading="saving">加買</NButton></div>
    </form>

    <form v-else-if="mode === 'sell'" class="box" @submit.prevent="doSell">
      <div class="fields">
        <NumField v-model="sell.shares" label="賣了幾股" int :min="1" :max="holding.shares">
          <template #suffix><NButton text type="primary" size="small" @click="sell.shares = holding.shares">全部</NButton></template>
        </NumField>
        <NumField v-model="sell.price" label="成交價" :unit="unit">
          <template v-if="holding.close" #suffix><NButton text type="primary" size="small" @click="sell.price = holding.close">收盤價</NButton></template>
        </NumField>
        <DateField v-model="sell.sold_on" label="賣出日期" />
      </div>
      <div class="go"><NButton type="primary" attr-type="submit" :loading="saving">記下賣出</NButton></div>
    </form>

    <div v-else class="box">
      <form class="box" @submit.prevent="addEntry(other.kind, other)">
        <div class="fields">
          <div class="f"><span>種類</span><NSelect v-model:value="other.kind" :options="OTHER" aria-label="種類" class="kindsel" /></div>
          <NumField v-if="other.kind === 'cash_dividend'" v-model="other.amount" label="配息金額" :unit="unit" />
          <NumField v-else v-model="other.shares" :label="SHARES_LABEL[other.kind]" unit="股" int :min="1" />
          <NumField v-if="other.kind === 'transfer_in'" v-model="other.price" label="均價" :unit="unit" placeholder="可空白" />
          <DateField v-model="other.date" label="日期" />
        </div>
        <div class="go"><NButton type="primary" attr-type="submit" :loading="saving">加一筆</NButton></div>
      </form>
      <!-- 停損價：自己設，網站只寫有沒有碰到，不叫你賣（12/23 審查） -->
      <form v-if="!isUs(holding.stock_id)" class="box line" @submit.prevent="saveStop">
        <div class="fields"><NumField v-model="stopDraft" label="停損價（碰到會寫在「今天」頁）" unit="元" placeholder="可空白" /></div>
        <div class="go"><NButton attr-type="submit" secondary :loading="saving" :disabled="stopDraft === (holding.stop ?? null)">存停損價</NButton></div>
      </form>
      <div class="line"><NButton text class="rm" @click="remove">移出這檔（登記錯時用）</NButton></div>
    </div>

    <p v-if="err" class="error small" role="alert">{{ err }}</p>
    <p v-else-if="ok" class="small" role="status">{{ ok }}</p>

    <Loading v-if="!ready" />
    <!-- 沒有明細的那檔只有上面那幾個數字，不用再列一次 -->
    <div v-else-if="entries.length" class="rows">
      <div v-for="e in entries" :key="e.id" class="erow" :class="{ editing: editId === e.id }">
        <template v-if="editId !== e.id">
          <span class="d num">{{ shortDay(e.date) }}</span>
          <span class="k">{{ KIND_NAME[e.kind] || e.kind }}</span>
          <span class="n num">{{ amountText(e) }}</span>
          <span class="c num muted">{{ e.after_cost != null ? `均價 ${price(e.after_cost)}` : "" }}</span>
          <button v-if="e.kind !== 'sell'" type="button" class="eb" :aria-label="`改 ${shortDay(e.date)} ${KIND_NAME[e.kind]}`" @click="startEdit(e)"><Icon name="edit" /></button>
          <span v-else />
        </template>
        <form v-else class="box" @submit.prevent="saveEdit(e)">
          <strong>{{ KIND_NAME[e.kind] }}</strong>
          <div class="fields">
            <NumField v-if="has(e.kind).shares" v-model="draft.shares" label="股數" unit="股" int :min="1" />
            <NumField v-if="has(e.kind).price" v-model="draft.price" :label="e.kind === 'buy' ? '成交價' : '均價'" :unit="unit" />
            <NumField v-if="has(e.kind).amount" v-model="draft.amount" label="配息金額" :unit="unit" />
            <DateField v-model="draft.date" label="日期" />
          </div>
          <div class="go">
            <NButton type="primary" attr-type="submit" :loading="saving">存</NButton>
            <NButton @click="editId = null">取消</NButton>
            <!-- 刪只在改的時候出現，不會跟「改」擠在一起按錯（驗收 7） -->
            <NButton v-if="e.kind !== 'open'" quaternary class="delbtn" @click="del(e)">刪掉這筆</NButton>
          </div>
        </form>
      </div>
    </div>
    <p v-if="sum && !sum.cost_known" class="warn">有轉入沒填均價，在上面「改股數均價」填券商的均價就會對。</p>
  </div>
</template>

<script setup>
import Icon from "./Icon.vue";
import { computed, onMounted, ref, watch } from "vue";
import { NButton, NSelect, NTab, NTabs, useDialog } from "naive-ui";
import DateField from "./DateField.vue";
import Loading from "./Loading.vue";
import NumField from "./NumField.vue";
import { ask } from "../ask.js";
import { api, money, price } from "../api.js";
import { shortDay } from "../dates.js";
import { isUs, sharesText } from "../holdings.js";
import { recordSale } from "../sell.js";
import { todayTaipei } from "../when.js";

const props = defineProps({ holding: { type: Object, required: true } });
const emit = defineEmits(["changed", "sold", "removed"]);
const dialog = useDialog();

const KIND_NAME = { open: "原本登記", buy: "買進", transfer_in: "轉入", cost_adjust: "調整成本", match: "對帳", stock_dividend: "配股",
  split: "分割", cash_dividend: "配息", sell: "賣出" };
const OTHER = [["cash_dividend", "配息"], ["stock_dividend", "配股"], ["split", "分割"], ["transfer_in", "從別家券商轉入"]].map(([value, label]) => ({ value, label }));
const SHARES_LABEL = { stock_dividend: "配到幾股", split: "多出來的股數", transfer_in: "轉入幾股" };
const has = (k) => ({ shares: !["cost_adjust", "cash_dividend"].includes(k), price: ["open", "cost_adjust", "match", "buy", "transfer_in"].includes(k),
  amount: k === "cash_dividend" });
const unit = computed(() => (isUs(props.holding.stock_id) ? "美元" : "元"));
const amountText = (e) => {
  if (e.kind === "cash_dividend") return `${isUs(props.holding.stock_id) ? "US$" : "NT$"}${money(e.amount)}`;
  if (e.kind === "cost_adjust") return `改成 ${price(e.price)}`;
  if (e.kind === "match") return `改成 ${money(e.shares)} 股 @ ${price(e.price)}`;
  const n = `${e.kind === "sell" ? "−" : "+"}${money(e.shares)} 股`;
  return e.price != null ? `${n} @ ${price(e.price)}` : n;
};

const mode = ref("match");
const ready = ref(false);
const saving = ref(false);
const err = ref("");
const ok = ref("");
const clear = () => { err.value = ""; ok.value = ""; };
const entries = ref([]);
const sum = ref(null);
const take = (r) => { entries.value = r.entries; sum.value = r.summary; };
onMounted(async () => {
  try { take(await api.get(`/holdings/${props.holding.id}/entries`)); ready.value = true; } catch (e) { err.value = `明細讀不到：${e.message}`; }
});

// 存的動作都走這裡：日期看不懂（""）就不存
async function run(day, fn) {
  if (saving.value) return;
  clear();
  if (day === "") { err.value = "日期看不懂或在今天之後，沒有存。打 20251224 這樣就好"; return; }
  saving.value = true;
  try { await fn(); } catch (e) { err.value = `沒存成功：${e.message}`; }
  saving.value = false;
}
const need = (cond, text) => { if (!cond) throw new Error(text); };
const nowText = (r) => `現在 ${sharesText(r.shares)}${r.cost != null ? `、均價 ${price(r.cost)}` : ""}`;

// 改成和券商一樣
const fromHolding = () => ({ shares: props.holding.shares, cost: props.holding.cost ?? null, bought_on: props.holding.bought_on ? String(props.holding.bought_on).slice(0, 10) : null });
const m = ref(fromHolding());
watch(() => [props.holding.shares, props.holding.cost, props.holding.bought_on].join("|"), () => { m.value = fromHolding(); });
const saveMatch = () => run(entries.value.length ? null : m.value.bought_on, async () => {
  need(m.value.shares > 0, "股數要大於 0");
  const body = { shares: m.value.shares, cost: m.value.cost ?? null };
  if (!entries.value.length) body.bought_on = m.value.bought_on;
  take(await api.put(`/holdings/${props.holding.id}/match`, body));
  ok.value = `存好了：${nowText(body)}`;
  emit("changed");
});

// 加買、其他
const newBuy = () => ({ shares: null, price: null, date: todayTaipei() });
const buy = ref(newBuy());
const newOther = () => ({ kind: "cash_dividend", shares: null, price: null, amount: null, date: todayTaipei() });
const other = ref(newOther());
const addEntry = (kind, x) => run(x.date, async () => {
  const h = has(kind);
  need(x.date, "日期要填");
  if (h.shares) need(x.shares > 0, "股數要填");
  if (kind === "buy") need(x.price != null, "成交價要填");
  if (h.amount) need(x.amount > 0, "金額要填");
  take(await api.post(`/holdings/${props.holding.id}/entries`, { kind, date: x.date, shares: h.shares ? x.shares : null,
    price: h.price ? x.price ?? null : null, amount: h.amount ? x.amount : null }));
  ok.value = `記好了：${nowText(sum.value)}`;
  buy.value = newBuy();
  other.value = { ...newOther(), kind: other.value.kind };
  emit("changed");
});

const stopDraft = ref(props.holding.stop ?? null);
const saveStop = () => run(null, async () => {
  const h = props.holding;
  await api.put(`/holdings/${h.id}`, { stock_id: h.stock_id, shares: h.shares, cost: h.cost ?? null,
    bought_on: h.bought_on || null, stop: stopDraft.value ?? null, note: h.note || "" });
  ok.value = "停損價存好了";
  emit("changed");
});

// 改一筆明細
const editId = ref(null);
const draft = ref({});
function startEdit(e) {
  clear();
  editId.value = e.id;
  draft.value = { date: String(e.date || todayTaipei()).slice(0, 10), shares: e.shares ?? null, price: e.price ?? null, amount: e.amount ?? null, fee: e.fee ?? null, note: e.note ?? null };
}
const saveEdit = (e) => run(draft.value.date, async () => {
  need(draft.value.date, "日期要填");
  const was = sum.value ? nowText(sum.value) : "";
  take(await api.put(`/holdings/${props.holding.id}/entries/${e.id}`, draft.value));
  editId.value = null;
  const now = nowText(sum.value);
  // 後面有調整成本或對帳的話，改前面那筆不會動到現在的數字，要講，不然像沒存到
  ok.value = `存好了：${now}${now === was ? "（沒有變）" : ""}`;
  emit("changed");
});
async function del(e) {
  if (!(await ask(dialog, `刪掉 ${shortDay(e.date)} 這筆「${KIND_NAME[e.kind]}」？股數和均價會照剩下的明細重算。`, { yes: "刪掉", danger: true }))) return;
  await run(null, async () => {
    take(await api.del(`/holdings/${props.holding.id}/entries/${e.id}`));
    editId.value = null;
    ok.value = `刪掉了${sum.value ? `：${nowText(sum.value)}` : ""}`;
    emit("changed");
  });
}

const sell = ref({ shares: null, price: null, sold_on: todayTaipei() });
async function doSell() {
  const s = sell.value, close = props.holding.close;
  if (close && s.price > 0 && Math.abs(s.price / close - 1) > 0.1
    && !(await ask(dialog, `成交價 ${s.price} 和最近收盤價 ${close} 差了一成以上，確定沒打錯？`, { yes: "沒打錯，記下來" }))) return;
  await run(s.sold_on, async () => {
    need(s.shares > 0, "賣了幾股要填");
    need(s.price > 0, "成交價要填");
    const r = await recordSale({ holdingId: props.holding.id, stockId: props.holding.stock_id, shares: s.shares, price: s.price, soldOn: s.sold_on });
    sell.value = { shares: null, price: null, sold_on: todayTaipei() };
    if (r.left) take(await api.get(`/holdings/${props.holding.id}/entries`));
    emit("sold", r);
  });
}
async function remove() {
  const h = props.holding;
  if (!(await ask(dialog, `把 ${h.stock_id} ${h.name || ""}和它的明細移出持倉？只在登記錯的時候用，不會記賺賠。`, { yes: "移出", danger: true }))) return;
  await run(null, async () => { await api.del(`/holdings/${h.id}`); emit("removed"); });
}
</script>

<style scoped>
.hl { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; padding: 12px 0 4px; cursor: default; max-width: 660px; }
.modes :deep(.n-tabs-tab) { min-height: 36px; }
.box { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
.go { display: flex; gap: 10px; align-items: center; }
.go :deep(.n-button) { min-width: 88px; }
.line { border-top: 1px solid var(--line); padding-top: 12px; }
.rows { display: grid; grid-template-columns: minmax(0, 1fr); border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.erow { display: grid; grid-template-columns: 5.6em 4.2em 1fr auto 40px; gap: 8px; align-items: center; min-height: 44px; padding: 2px 4px 2px 12px;
  border-bottom: 1px solid var(--line); font-size: var(--fs-small); }
.erow:last-child { border-bottom: 0; }
.erow.editing { display: block; background: var(--card-2); padding: 12px; }
.erow .d { color: var(--muted); }
.eb { width: 40px; height: 40px; display: grid; place-items: center; padding: 0; border: 0; background: none; color: var(--muted); }
.delbtn { margin-left: auto; color: var(--muted); }
.rm { color: var(--muted); }
.warn { color: var(--warn); margin: 0; font-size: var(--fs-small); }
.small { font-size: var(--fs-small); margin: 0; }
@media (max-width: 480px) {
  .erow { grid-template-columns: 5.4em 4.1em 1fr 40px; gap: 6px; padding-left: 10px; }
  .erow .n { text-align: right; }
  .erow .c { display: none; }
}
</style>
