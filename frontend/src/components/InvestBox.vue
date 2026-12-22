<!-- 今天要投入的錢，照規則會怎麼分（使用者 12/22）：只是規則算出來的分法，不是買進建議，網站不下單 -->
<template>
  <div class="card invest" :class="{ dim: stale }">
    <label class="amt">
      <span>今天要投入多少錢？</span>
      <NInputNumber v-model:value="budget" :show-button="false" :min="0" clearable placeholder="例如 50000" :format="fmtMoney" :parse="parseMoney"
        :input-props="{ inputmode: 'numeric', 'aria-label': '今天要投入多少錢' }"><template #prefix>NT$</template></NInputNumber>
      <div class="quick">
        <NButton v-for="x in [10000, 30000, 50000, 100000]" :key="x" size="small" secondary @click="budget = x">{{ x / 10000 }} 萬</NButton>
      </div>
    </label>
    <p v-if="stale" class="warn small">資料還沒更新到最新，下面的股數用的是舊收盤價，先參考就好。</p>
    <div v-if="cards.length" class="cards">
      <div v-for="c in cards" :key="c.key" class="opt">
        <strong>{{ c.name }}</strong>
        <div v-for="l in c.lines" :key="l.id" class="ln num">{{ l.id }}：約 {{ l.shares.toLocaleString("zh-TW") }} 股（收盤 {{ l.price ?? "—" }}）</div>
        <div class="muted small num">共 NT${{ Math.round(c.spent).toLocaleString("zh-TW") }}（含手續費約 {{ c.lines.reduce((s, l) => s + l.fee, 0) }} 元），剩 {{ Math.round(c.left).toLocaleString("zh-TW") }} 元</div>
        <div v-if="c.dd != null" class="small">回測每年平均 {{ (c.cagr * 100).toFixed(0) }}%；最慘一次從高點跌 {{ Math.abs(c.dd * 100).toFixed(0) }}%，這筆錢會一度少約 NT${{ c.ddMoney.toLocaleString("zh-TW") }}</div>
      </div>
    </div>
    <p v-if="!target && budget > 0" class="muted small">讀不到 ETF 換檔規則現在的狀態，先只列一直拿 0050。</p>
    <p class="muted small note">{{ INVEST_NOTE }}</p>
  </div>
</template>

<script setup>
import { NButton, NInputNumber } from "naive-ui";
import { fmtMoney, parseMoney } from "../holdings.js";
import { computed, onMounted, ref } from "vue";
import { api } from "../api.js";
import { settings } from "../settings.js";
import { INVEST_NOTE, investPlans } from "../invest.js";
import PLAN_STATS from "../plans.json";

const props = defineProps({ target: { type: String, default: null }, stale: Boolean });
const budget = ref(null);
const px = ref({});
onMounted(async () => {
  for (const id of ["0050", "00631L"]) {
    try {
      const hit = (await api.get(`/stocks?q=${id}`)).find((s) => s.stock_id === id);
      if (hit?.close) px.value = { ...px.value, [id]: hit.close };
    } catch { /* 略過 */ }
  }
});
const cards = computed(() => investPlans(Number(budget.value) || 0,
  { px: px.value, target: props.target, discount: settings.fee_discount, stats: PLAN_STATS.plans || {} }));
</script>

<style scoped>
.invest { display: grid; gap: 10px; }
.amt { display: grid; gap: 6px; font-weight: 600; }
.quick { display: flex; gap: 6px; flex-wrap: wrap; font-weight: 400; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
.opt { border: 1px solid var(--line); border-radius: 12px; padding: 12px; display: grid; gap: 4px; background: var(--card-2); }
.ln { font-size: var(--fs-body); }
.small { font-size: var(--fs-small); line-height: 1.5; }
.warn { color: var(--warn); margin: 0; }
.note { margin: 0; }
.dim .opt { opacity: 0.7; }
</style>
