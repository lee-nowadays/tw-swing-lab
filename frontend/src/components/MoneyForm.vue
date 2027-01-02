<!-- 資產頁：加一筆、改一筆現金或信貸。只填銀行名字和金額，沒有帳號欄位 -->
<template>
  <form class="mform" @submit.prevent="save">
    <label class="f"><span :class="{ warn: tried && bankBad }">銀行{{ tried && bankBad ? `：${bankBad}` : "" }}</span>
      <NInput v-model:value="x.bank" :maxlength="20" :placeholder="loan ? '例如 國泰信貸' : '例如 國泰活存'" :status="tried && bankBad ? 'error' : undefined"
        :input-props="{ 'aria-label': '銀行', autocomplete: 'off', enterkeyhint: 'next' }" /></label>
    <template v-if="!loan">
      <div class="f"><span>幣別</span><div class="opts"><button v-for="[k, n] in [['TWD', '台幣'], ['USD', '美元']]" :key="k" type="button" class="opt" :aria-pressed="x.ccy === k" @click="x.ccy = k">{{ n }}</button></div></div>
      <NumField v-model="x.amount" label="餘額" :must="tried ? '必填' : ''" :max="1e12"><template #suffix>{{ x.ccy === "USD" ? "美元" : "元" }}{{ near(x.amount) }}</template></NumField>
      <p v-if="due" class="warn">最近買賣的交割款 {{ shortDay(due) }} 才扣款或入帳，請先從餘額扣掉買進的錢、加上賣出的錢</p>
    </template>
    <template v-else>
      <NumField v-model="x.left" label="貸款餘額" :must="tried ? '必填' : ''" :max="1e12"><template #suffix>元{{ near(x.left) }}</template></NumField>
      <NumField v-model="x.monthly" label="月付金" :max="1e12" placeholder="選填，用來算現金夠繳幾個月"><template #suffix>元{{ near(x.monthly) }}</template></NumField>
      <div class="two">
        <NumField v-model="x.rate" label="利率" unit="%" :max="100" placeholder="選填" />
        <label class="f"><span :class="{ warn: endBad }">到期日{{ endBad ? "：格式錯誤" : "" }}</span>
          <NInput v-model:value="endText" placeholder="選填，例如 2031/5" :status="endBad ? 'error' : undefined" :input-props="{ 'aria-label': '到期日（年月）', autocomplete: 'off', enterkeyhint: 'done' }" /></label>
      </div>
    </template>
    <p v-if="err" class="error" role="alert">{{ err }}</p>
    <div class="ends">
      <NButton v-if="row" quaternary :disabled="busy" @click="$emit('remove')">刪除</NButton>
      <NButton type="primary" attr-type="submit" :loading="busy">儲存</NButton>
    </div>
  </form>
</template>

<script setup>
import { computed, reactive, ref } from "vue";
import { NButton, NInput } from "naive-ui";
import NumField from "./NumField.vue";
import { shortDay } from "../dates.js";
import { todayTaipei } from "../when.js";
import { bankProblem, monthText, parseMonth, wan } from "../wealth.js";

const props = defineProps({ loan: Boolean, row: { type: Object, default: null }, busy: Boolean, err: { type: String, default: "" }, due: { type: String, default: "" } });
const emit = defineEmits(["save", "remove"]);
const odd = (v) => Number.isNaN(v), none = (v) => v == null || odd(v);
const x = reactive({ bank: "", ccy: "TWD", amount: null, left: null, rate: null, monthly: null, ...(props.row || {}) });
const endText = ref(monthText(props.row?.end)), tried = ref(false);
const bankBad = computed(() => bankProblem(x.bank)), endBad = computed(() => tried.value && parseMonth(endText.value) === "");
// 改過還沒存：關掉之前先問（頁面用 ref 讀）
const same = (a, b) => (a ?? null) === (b ?? null) || (odd(a) && odd(b));
const was = { bank: "", ccy: "TWD", amount: null, left: null, rate: null, monthly: null, ...(props.row || {}) };
const dirty = () => Object.keys(was).some((k) => !same(x[k], was[k])) || endText.value !== monthText(props.row?.end);
defineExpose({ dirty });
const near = (v) => (v >= 1e4 ? `（約 ${wan(v)}）` : "");
function save() {
  tried.value = true;
  const end = parseMonth(endText.value);
  if (bankBad.value || (props.loan ? none(x.left) || odd(x.rate) || odd(x.monthly) || end === "" : none(x.amount))) return;
  const bank = x.bank.trim(), on = todayTaipei();
  emit("save", props.loan ? { bank, left: x.left, rate: x.rate, monthly: x.monthly, end, on } : { bank, ccy: x.ccy, amount: x.amount, on });
}
</script>

<style scoped>
.mform { display: grid; gap: 14px; }
.mform .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.mform p { margin: 0; }
.mform .warn { color: var(--warn); }
.ends { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 10px; }
.ends .n-button { height: 48px; }
</style>
