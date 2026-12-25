<!-- 美股資料比「現在應該要有的那天」舊、或上次更新失敗：每一頁都說（台股那邊是 StaleNote） -->
<template>
  <p v-if="text" class="stale-line">{{ text }}</p>
</template>

<script setup>
import { computed } from "vue";
import { usStaleText } from "../../us.js";

const props = defineProps({ date: { type: String, default: "" }, fresh: { type: Object, default: null } });
const text = computed(() => usStaleText(props.date, props.fresh));
</script>
