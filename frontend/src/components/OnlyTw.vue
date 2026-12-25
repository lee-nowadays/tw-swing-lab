<!-- 這一頁（或這一段）現在只有台股：切在美股時說清楚，不要拿台股的數字頂替 -->
<template>
  <div class="card"><h1 v-if="title" class="t">{{ title }}</h1><p><b><slot /></b></p>
    <NButton type="primary" @click="setMarket('tw')">切到台股看</NButton></div>
</template>
<script setup>
import { NButton } from "naive-ui";
import { setMarket } from "../market.js";
defineProps({ title: { type: String, default: "" } });
</script>
<style scoped>.t { margin: 0 0 8px; font-size: var(--fs-h1); } p { margin: 0 0 12px; }</style>
