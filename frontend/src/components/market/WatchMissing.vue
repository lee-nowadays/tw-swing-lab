<!-- 自選股裡、選股表沒有的那幾檔：不說的話看起來像自選股自己不見了，也沒有 ★ 可以拿掉 -->
<template>
  <p v-if="ids.length" class="wm muted">沒有數字：
    <span v-for="id in ids" :key="id" class="one"><button type="button" :aria-label="`${id} 移出自選`" @click="drop(id)">★</button><RouterLink :to="`/stock/${id}`">{{ id }}</RouterLink></span>
    （最近 5 天沒有成交，或不是普通股、ETF）</p>
</template>

<script setup>
import { computed } from "vue";
import { useMessage } from "naive-ui";
import { toggleWatch, watch } from "./data.js";
import { missingIds } from "./missing.js";

const props = defineProps({ byId: Map });
const message = useMessage();
const ids = computed(() => missingIds(watch.ids, props.byId));
const drop = (id) => toggleWatch(id).catch((e) => message.error(`自選沒存成功：${e.message}`));
</script>

<style scoped>
.wm { margin: 8px 0 0; font-size: var(--fs-small); line-height: 1.6; }
.one { display: inline-flex; align-items: center; margin-right: 8px; }
.one button { border: 0; background: none; padding: 0; min-width: 40px; min-height: 36px; margin: -6px 0; font: inherit; color: var(--warn); cursor: pointer; }
</style>
