<!-- 資產頁：薪水（實拿）和每月花費，一張表填完按一次存（使用者 12/29）。信貸的月付已經在信貸那裡，不用再填 -->
<template>
  <form class="bform" @submit.prevent="save">
    <NumField v-model="pay" label="薪水（每月實拿）" unit="元" :max="1e12" />
    <fieldset>
      <legend>每月花費（信貸不用填）</legend>
      <div v-for="(r, i) in rows" :key="r.id" class="row">
        <NInput v-model:value="r.name" :maxlength="20" placeholder="房租、吃飯、訂閱" :status="tried && nameBad(r) ? 'error' : undefined" :input-props="{ 'aria-label': `第 ${i + 1} 項花費`, autocomplete: 'off', enterkeyhint: 'next' }" />
        <NumField v-model="r.amount" :label="`${r.name || `第 ${i + 1} 項`} 金額`" :must="tried && r.name.trim() ? '要填' : ''" :max="1e12" />
        <button type="button" class="ccy" :aria-label="`${r.name || `第 ${i + 1} 項`} 現在是${r.ccy === 'USD' ? '美元' : '台幣'}，按了換`" @click="r.ccy = r.ccy === 'USD' ? 'TWD' : 'USD'">{{ r.ccy === "USD" ? "美元" : "元" }}</button>
        <button type="button" class="del" :aria-label="`拿掉 ${r.name || `第 ${i + 1} 項`}`" @click="rows.splice(i, 1)">✕</button>
      </div>
      <NButton v-if="rows.length < 40" @click="rows.push(blank())">加一項</NButton>
    </fieldset>
    <p v-if="tried && rows.some(nameBad)" class="error" role="alert">有金額的那一項要寫名稱</p>
    <p v-if="err" class="error" role="alert">{{ err }}</p>
    <NButton type="primary" attr-type="submit" :loading="busy" block>儲存</NButton>
  </form>
</template>

<script setup>
import { reactive, ref } from "vue";
import { NButton, NInput } from "naive-ui";
import NumField from "./NumField.vue";
import { sameData } from "../wealth.js";

const props = defineProps({ budget: { type: Object, default: null }, busy: Boolean, err: { type: String, default: "" } });
const emit = defineEmits(["save"]);
let n = 0;
const blank = () => ({ id: (n += 1), name: "", amount: null, ccy: "TWD" });
const pay = ref(props.budget?.pay ?? null), tried = ref(false);
const rows = reactive((props.budget?.costs || []).map((c) => ({ ...blank(), ...c })));
if (!props.budget?.costs?.length) rows.push(blank());
const empty = (r) => !r.name.trim() && r.amount == null;
const nameBad = (r) => !empty(r) && !r.name.trim();
// 空白的列不算；一項都沒有就是沒填
const made = () => {
  const costs = rows.filter((r) => !empty(r)).map((r) => ({ name: r.name.trim(), ccy: r.ccy, amount: r.amount }));
  return { pay: pay.value, costs: costs.length ? costs : null };
};
const dirty = () => !sameData(made(), { pay: props.budget?.pay ?? null, costs: props.budget?.costs?.length ? props.budget.costs : null });
defineExpose({ dirty });
function save() {
  tried.value = true;
  const x = made();
  if (Number.isNaN(x.pay) || rows.some((r) => !empty(r) && (nameBad(r) || r.amount == null || Number.isNaN(r.amount)))) return;
  emit("save", x.pay == null && x.costs == null ? null : x);
}
</script>

<style scoped>
.bform, fieldset { display: grid; gap: 14px; }
fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
legend { padding: 0 0 8px; font-weight: 600; }
p { margin: 0; }
.row { display: grid; grid-template-columns: minmax(0, 1fr) 96px 56px 40px; gap: 8px; align-items: center; }
/* 金額的欄位名稱只給報讀軟體：左邊那格就是名稱，不再寫一次 */
.row :deep(.f > span) { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.row :deep(.f) { position: relative; }
.ccy, .del { min-height: 44px; border: 0; background: none; font: inherit; }
.ccy { color: var(--accent); border: 1px solid var(--line); border-radius: 8px; }
.del { color: var(--muted); }
.bform > .n-button { height: 48px; }
</style>
