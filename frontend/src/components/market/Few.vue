<template>
  <!-- 只有一個點：不畫線，只寫數字 -->
  <div v-if="have < 2" class="few">
    <p v-if="!have" class="muted">尚無資料。</p>
    <p v-else><span class="muted">{{ md(dates[lastIdx]) }}：</span>
      <template v-for="(v, i) in values" :key="i"><template v-if="i">、</template>{{ names[i] }} <b>{{ v[lastIdx] == null ? "—" : fmt(v[lastIdx]) }}</b></template></p>
    <p class="muted small">{{ accumText(have, need) || "資料累積中" }}，累積 2 天以上才會有走勢圖。</p>
  </div>
  <template v-else>
    <slot />
    <p v-if="have < need" class="muted small">目前只有 {{ have }} 天，{{ accumText(have, need) }}。</p>
  </template>
</template>

<script setup>
// 歷史還很短的圖：一個點畫不出線，改寫數字；天數不夠時在圖下面寫「資料累積中（還差 N 天）」
import { computed } from "vue";
import { md } from "./fmt.js";
import { accumText } from "../../freshness.js";

const props = defineProps({
  dates: { type: Array, required: true },
  values: { type: Array, required: true }, // [[...], [...]]：每條線的值，和 dates 一樣長
  names: { type: Array, default: () => [] },
  fmt: { type: Function, default: (v) => String(v) },
  need: { type: Number, default: 20 }, // 幾天才算「夠看」
});
const filled = computed(() => props.dates.map((_, i) => props.values.some((v) => v && v[i] != null)));
const have = computed(() => filled.value.filter(Boolean).length);
const lastIdx = computed(() => filled.value.lastIndexOf(true));
</script>

<style scoped>
.few p { margin: 4px 0; }
.small { font-size: var(--fs-small); }
</style>
