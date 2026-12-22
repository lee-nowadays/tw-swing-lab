<!-- 這一頁的資料比「現在應該要有的那天」舊：每一頁都提醒（獨立審查 d/e-2：以前只有今天頁會說） -->
<template>
  <p v-if="text" class="stale-note">{{ text }}</p>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { getFreshness, staleLine } from "../freshness.js";

const props = defineProps({ date: { type: String, default: "" }, what: { type: String, default: "這頁的資料" } });
const f = ref(null);
onMounted(() => getFreshness().then((x) => (f.value = x)).catch(() => {}));
const text = computed(() => staleLine(props.date, f.value?.expected, props.what));
</script>

<style scoped>
.stale-note { margin: 0 4px 12px; padding: 8px 12px; border-radius: 10px; font-size: 0.88rem; color: var(--warn);
  background: color-mix(in srgb, var(--warn) 10%, transparent); border: 1px solid color-mix(in srgb, var(--warn) 40%, transparent); }
</style>
