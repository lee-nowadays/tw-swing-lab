<template>
  <main :class="{ wide: route.path === '/' }"><RouterView /></main>
  <nav class="tabs" aria-label="頁面">
    <RouterLink to="/" exact-active-class="on">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 20h18M6 16l4-5 3 3 5-7" /></svg>
      <span>市場</span>
    </RouterLink>
    <RouterLink to="/today" active-class="on">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 11l3 3 8-8M20 12v7a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h11" /></svg>
      <span>我的操作</span>
    </RouterLink>
    <RouterLink to="/holdings" active-class="on">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h10" /></svg>
      <span>持倉</span>
      <b v-if="alertCount" class="badge" :aria-label="`${alertCount} 檔該賣`">{{ alertCount }}</b>
    </RouterLink>
    <RouterLink to="/details" active-class="on">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 19V9M10 19V5M16 19v-7M22 19H2" /></svg>
      <span>細節</span>
    </RouterLink>
  </nav>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { getToday } from "./api.js";

const route = useRoute();

// 持倉分頁上的數字：有幾檔該賣。讀不到就不顯示，不影響其他頁。
const alertCount = ref(0);
onMounted(async () => {
  try { alertCount.value = ((await getToday()).alerts || []).length; } catch { /* 略過 */ }
});
</script>

<style scoped>
.tabs { position: fixed; left: 0; right: 0; bottom: 0; z-index: 10; display: flex; justify-content: center;
  height: calc(var(--nav-h) + env(safe-area-inset-bottom)); padding-bottom: env(safe-area-inset-bottom);
  background: color-mix(in srgb, var(--bg) 92%, transparent); backdrop-filter: blur(10px);
  border-top: 1px solid var(--line); }
main.wide { max-width: 1200px; }
.tabs a { position: relative; flex: 1; max-width: 200px; display: flex; flex-direction: column; align-items: center;
  justify-content: center; gap: 3px; color: var(--muted); font-size: 0.75rem; }
.tabs a.on { color: var(--text); font-weight: 600; }
.tabs svg { width: 24px; height: 24px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.badge { position: absolute; top: 6px; left: calc(50% + 6px); min-width: 18px; height: 18px; padding: 0 5px;
  border-radius: 9px; background: var(--warn); color: var(--bg); font-size: 0.7rem; line-height: 18px; text-align: center; }
</style>
