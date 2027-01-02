<!-- 自選股裡、選股表沒有的那幾檔：不說的話看起來像自選股自己不見了，也沒有 ★ 可以拿掉 -->
<template>
  <p v-if="ids.length" class="wm muted">無資料：
    <span v-for="id in ids" :key="id" class="one"><button type="button" :aria-label="`${id} 移出自選股`" @click="drop(id)">★</button><RouterLink :to="stockLink(id)">{{ id }}</RouterLink></span>
    {{ market.us ? "（不是標普 500、那斯達克 100 成分股或常用 ETF，或今天沒有資料；點代號可以看走勢）" : "（近 5 日沒有成交，或不是普通股、ETF）" }}</p>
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
const drop = (id) => toggleWatch(id).catch((e) => message.error(`自選股儲存失敗：${e.message}`));
</script>

<style scoped>
.wm { margin: 8px 0 0; font-size: var(--fs-small); line-height: 1.6; }
.one { display: inline-flex; align-items: center; margin-right: 8px; }
.one button { border: 0; background: none; padding: 0; min-width: 40px; min-height: 36px; margin: -6px 0; font: inherit; color: var(--warn); cursor: pointer; }
</style>
