<!-- 今天要投入的錢，照規則會怎麼分（使用者 12/22）：只是規則算出來的分法，不是買進建議，網站不下單 -->
<template>
  <div class="card invest" :class="{ dim: stale }">
    <div class="amt">
      <!-- 邊打邊算；全形、逗號認得，5萬會說看不懂（以前變成 5） -->
      <NumField v-model="budget" label="可買股數試算（依 ETF 轉換策略）" unit="元" int placeholder="例如 50000" />
      <div class="quick">
        <NButton v-for="x in [10000, 30000, 50000, 100000]" :key="x" secondary @click="budget = x">{{ x / 10000 }} 萬</NButton>
      </div>
    </div>
    <template v-if="groups.length">
      <!-- 買到的東西一樣的配法併成一張（使用者 12/22：三張一模一樣看不出用意） -->
      <p v-if="full.on && groups.length === 1 && cards.length > 1" class="small same">{{ sameText }}</p>
      <div class="cards" :class="{ one: groups.length === 1 }">
        <div v-for="g in groups" :key="g.sig" class="opt">
          <div v-if="groups.length > 1" class="names">
            <span v-for="n in g.names" :key="n" class="chip">{{ n }}</span>
          </div>
          <div v-for="l in g.lines" :key="l.id" class="ln num"><b>{{ l.id }}</b>：{{ lotsText(l.shares) }}</div>
          <div class="muted small num">收盤價 {{ g.lines.map((l) => l.price ?? "—").join("、") }}・合計 NT${{ Math.round(g.spent).toLocaleString("zh-TW") }}（含手續費約 {{ g.fee }} 元）・剩 {{ g.left.toLocaleString("zh-TW") }} 元</div>
          <!-- 12/23 審查：全部投入的選項是 100% 正二，兩倍槓桿的話要放在這裡，不是只在名詞解析 -->
          <p v-if="levShare(g) > 0" class="lev small">{{ levText(g) }}</p>
          <details v-if="g.lines.some((l) => l.shares > 0 && l.price > 0)" class="how small">
            <summary>怎麼下單（整股和零股要分開下）</summary>
            <ol><li v-for="(t, i) in steps(g)" :key="i">{{ t }}</li></ol>
          </details>
        </div>
      </div>
      <details v-if="full.on && cards.some((c) => c.cagr != null)" class="bt">
        <summary>三種配置的回測績效</summary>
        <table class="bttbl">
          <thead><tr><th>配置</th><th>年化報酬率</th><th>最大跌幅</th></tr></thead>
          <tbody>
            <tr v-for="c in cards" :key="c.key"><td>{{ c.name }}</td>
              <td class="num">{{ c.cagr == null ? "—" : `${(c.cagr * 100).toFixed(0)}%` }}</td>
              <td class="num">{{ c.ddMoney == null ? "—" : `約 NT$${c.ddMoney.toLocaleString("zh-TW")}` }}</td></tr>
          </tbody>
        </table>
        <p class="muted small">最大跌幅：回測期間從高點到低點的最大跌幅，換算成你的投入金額。過去績效不代表未來表現。</p>
      </details>
    </template>
    <p v-if="noPrice" class="warn small">尚無收盤價，無法試算。</p>
    <p v-if="!target && budget > 0" class="warn small">ETF 轉換策略資料載入失敗，只試算長期持有 0050。</p>
    <p v-if="groups.length" class="muted small note">{{ waits ? `${dayOr(expected, "最新").trimStart()}收盤價尚未更新，先` : "" }}用{{ dayOr(pxDate, "最近") }}收盤價估算。{{ INVEST_NOTE }}</p>
  </div>
</template>

<script>
import { ref } from "vue";
// 放在元件外面：畫面自動換成最新數字、切去別頁再回來，打好的金額還在
const budget = ref(null);
</script>

<script setup>
import { NButton } from "naive-ui";
import { computed, onMounted } from "vue";
import { api } from "../api.js";
import { full } from "../full.js";
import { settings } from "../settings.js";
import NumField from "./NumField.vue";
import { md } from "./market/fmt.js";
import { INVEST_NOTE, groupSame, investPlans } from "../invest.js";
import { buySteps, lotsText } from "../orders.js";
import PLAN_STATS from "../plans.json";

const props = defineProps({ target: { type: String, default: null }, stale: Boolean, expected: { type: String, default: "" } });
const px = ref({}), pxDate = ref("");
// 更新失敗、但收盤價已經有應該有的那天：不說收盤價沒更新
const waits = computed(() => props.stale && !(pxDate.value && props.expected && pxDate.value >= props.expected));
const dayOr = (day, word) => (day ? ` ${md(day)} ` : word);
onMounted(async () => {
  for (const id of ["0050", "00631L"]) {
    try {
      const hit = (await api.get(`/stocks?q=${id}`)).find((s) => s.stock_id === id);
      if (!hit?.close) continue;
      px.value = { ...px.value, [id]: hit.close };
      const on = String(hit.close_date || "").slice(0, 10);
      if (on && (!pxDate.value || on < pxDate.value)) pxDate.value = on; // 兩檔不同天：寫比較舊的那天
    } catch { /* 略過 */ }
  }
});
const cards = computed(() => investPlans(Number(budget.value) || 0,
  { px: px.value, target: props.target, discount: settings.fee_discount, stats: PLAN_STATS.plans || {} }));
const noPrice = computed(() => cards.value.some((c) => c.missing));
const groups = computed(() => (noPrice.value ? [] : groupSame(cards.value)));
// 正二佔這一組花的錢多少（0～1）
function levShare(g) {
  const lev = g.lines.filter((l) => l.id === "00631L").reduce((a, l) => a + l.shares * (l.price || 0), 0);
  const all = g.lines.reduce((a, l) => a + l.shares * (l.price || 0), 0);
  if (all > 0) return lev / all;
  return g.lines.some((l) => l.id === "00631L") ? (g.lines.every((l) => l.id === "00631L") ? 1 : 0.5) : 0;  // 讀不到價格時
}
function levText(g) {
  const w = levShare(g);
  const head = w > 0.95 ? "這個配置全部是正2（00631L，兩倍槓桿）" : `其中約 ${Math.round(w * 10) * 10}% 是正2（00631L，兩倍槓桿）`;
  return `${head}：大盤單日跌 10%，正2 約跌 20%；盤整震盪時淨值會慢慢耗損。${w > 0.95 ? "回測最大跌幅超過 40%。" : ""}`;
}
const steps = (g) => g.lines.filter((l) => l.shares > 0 && l.price > 0)
  .flatMap((l) => buySteps({ id: l.id, shares: l.shares, close: l.price, etf: true, day: "下一個交易日" }));
const sameText = computed(() => {
  const ids = groups.value[0]?.lines.map((l) => l.id).join("、");
  return props.target === "0050"
    ? `ETF 轉換策略目前持有 0050，三種配置這次都買進 ${ids}。`
    : `三種配置這次都買進 ${ids}。`;
});
</script>

<style scoped>
.invest { display: grid; gap: 10px; }
.amt { display: grid; gap: 6px; max-width: 360px; }
.quick { display: flex; gap: 6px; flex-wrap: wrap; }
.cards { display: grid; grid-template-columns: 1fr; gap: 10px; }
@media (min-width: 720px) { .cards:not(.one) { grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); } }
.lev { margin: 4px 0 0; color: var(--warn, #d29922); }
.how ol { margin: 6px 0 0; padding-left: 18px; display: grid; gap: 4px; }
.same { margin: 0; }
.names { display: flex; flex-wrap: wrap; gap: 4px; }
.bt > summary { cursor: pointer; font-size: var(--fs-small); color: var(--muted); }
.bttbl { width: 100%; margin-top: 8px; font-size: var(--fs-small); border-collapse: collapse; }
.bttbl th, .bttbl td { padding: 6px 4px; border-bottom: 1px solid var(--line); text-align: right; }
.bttbl th:first-child, .bttbl td:first-child { text-align: left; }
.bttbl th { color: var(--muted); font-weight: 500; }
.opt { border: 1px solid var(--line); border-radius: 12px; padding: 12px; display: grid; gap: 4px; align-content: start; background: var(--card-2); }
.ln { font-size: var(--fs-body); }
.small { font-size: var(--fs-small); line-height: 1.5; }
.stalenote { margin: 0; }
.note { margin: 0; }
.dim .opt { opacity: 0.7; }
</style>
