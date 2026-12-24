<template>
  <!-- 看不懂的詞（frontend/src/terms.js）：每頁把用到的專業詞列在 keys -->
  <details v-if="list.length" class="card terms">
    <summary>名詞解析</summary>
    <dl>
      <template v-for="t in list" :key="t.term">
        <dt>{{ t.term }}</dt>
        <dd>{{ t.text }}</dd>
      </template>
    </dl>
    <slot />
  </details>
</template>

<script setup>
import { computed } from "vue";
import { termsFor } from "../terms.js";

const props = defineProps({ keys: { type: Array, default: () => [] } });
const list = computed(() => termsFor(props.keys));
</script>

<style scoped>
.terms summary { cursor: pointer; font-weight: 600; }
.terms dl { margin: 10px 0 0; font-size: var(--fs-body); line-height: 1.5; }
.terms dt { font-weight: 600; margin-top: 8px; }
.terms dd { margin: 2px 0 0; color: var(--muted); }
</style>
