<!-- 自選股裡、選股表沒有的那幾檔：不說的話看起來像自選股自己不見了，也沒有 ★ 可以拿掉 -->
<template>
  <p v-if="ids.length" class="wm muted">沒有數字：
    <span v-for="id in ids" :key="id" class="one"><button type="button" :aria-label="`${id} 移出自選`" @click="drop(id)">★</button><RouterLink :to="stockLink(id)">{{ id }}</RouterLink></span>
    {{ market.us ? "（不在標普 500、那斯達克 100 和常用 ETF 裡，或今天沒抓到；點代號看走勢）" : "（最近 5 天沒有成交，或不是普通股、ETF）" }}</p>
</template>

<script setup>
import { computed } from "vue";
import { useMessage } from "naive-ui";
import { hereIds, toggleWatch } from "./data.js";
import { market, stockLink } from "../../market.js";
import { missingIds } from "./missing.js";

const props = defineProps({ byId: Map });
const message = useMessage();
const ids = computed(() => missingIds(hereIds(), props.byId));
const drop = (id) => toggleWatch(id).catch((e) => message.error(`自選沒存成功：${e.message}`));
</script>

<style scoped>
.wm { margin: 8px 0 0; font-size: var(--fs-small); line-height: 1.6; }
.one { display: inline-flex; align-items: center; margin-right: 8px; }
.one button { border: 0; background: none; padding: 0; min-width: 40px; min-height: 36px; margin: -6px 0; font: inherit; color: var(--warn); cursor: pointer; }
</style>
