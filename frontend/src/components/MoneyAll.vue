<!-- 資產頁：各家銀行的現金和信貸一次改完。沒變的不用動，存了日期都算今天 -->
<template>
  <form class="mall" @submit.prevent="save">
    <p v-if="due" class="warn">最近買賣的交割款 {{ shortDay(due) }} 才扣款或入帳，請先從餘額扣掉買進的錢、加上賣出的錢</p>
    <template v-for="[key, title, list] in groups" :key="key">
      <fieldset v-if="list.length">
        <legend>{{ title }}</legend>
        <div v-for="(r, i) in list" :key="i">
          <NumField v-model="r.v" :label="r.name" :must="tried ? '必填' : ''" :max="1e12"><template #suffix>{{ r.unit }}{{ r.v >= 1e4 ? `（約 ${wan(r.v)}）` : "" }}</template></NumField>
          <p v-if="r.guess != null && r.v !== r.guess" class="muted small">依月付金推算，餘額約 {{ moneyIn(r.guess) }}<button type="button" class="link" @click="r.v = r.guess">帶入</button></p>
        </div>
      </fieldset>
    </template>
    <p v-if="err" class="error" role="alert">{{ err }}</p>
    <NButton type="primary" attr-type="submit" :loading="busy" block>儲存（日期為今天）</NButton>
  </form>
</template>

<script setup>
import { reactive, ref } from "vue";
import { NButton } from "naive-ui";
import NumField from "./NumField.vue";
import { shortDay } from "../dates.js";
import { moneyIn } from "../holdings.js";
import { loanGuess, wan } from "../wealth.js";

const props = defineProps({ cash: { type: Array, required: true }, loans: { type: Array, required: true }, today: { type: String, required: true }, busy: Boolean, err: { type: String, default: "" }, due: { type: String, default: "" } });
const emit = defineEmits(["save"]);
const cash = reactive(props.cash.map((c) => ({ name: c.bank, unit: c.ccy === "USD" ? "美元" : "元", v: c.amount })));
const loans = reactive(props.loans.map((c) => ({ name: `${c.bank} 貸款餘額`, unit: "元", v: c.left, guess: loanGuess(c, props.today) })));
const groups = [["cash", "現金", cash], ["loans", "信貸", loans]], tried = ref(false);
const none = (v) => v == null || Number.isNaN(v);
const dirty = () => cash.some((r, i) => !Object.is(r.v, props.cash[i].amount)) || loans.some((r, i) => !Object.is(r.v, props.loans[i].left));
defineExpose({ dirty });
function save() {
  tried.value = true;
  if ([...cash, ...loans].some((r) => none(r.v))) return;
  const on = props.today, out = {};
  if (cash.length) out.cash = props.cash.map((c, i) => ({ ...c, amount: cash[i].v, on }));
  if (loans.length) out.loans = props.loans.map((c, i) => ({ ...c, left: loans[i].v, on }));
  emit("save", out);
}
</script>

<style scoped>
.mall, fieldset { display: grid; gap: 14px; }
fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
legend { padding: 0 0 8px; font-weight: 600; }
p { margin: 0; }
.warn { color: var(--warn); }
.small { font-size: var(--fs-small); display: flex; flex-wrap: wrap; align-items: center; gap: 0 10px; }
.link { border: 0; background: none; color: var(--accent); min-width: 44px; min-height: 44px; padding: 0 4px; font-size: inherit; }
.n-button { height: 48px; }
</style>
