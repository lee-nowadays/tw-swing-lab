<template>
  <main :class="{ wide }">
    <div v-if="freshLines.length" class="fresh" role="status">
      <p v-for="l in freshLines" :key="l">{{ l }}</p>
    </div>
    <RouterView />
  </main>
  <nav class="tabs" aria-label="頁面">
    <RouterLink to="/" exact-active-class="on">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 20h18M6 16l4-5 3 3 5-7" /></svg>
      <span>市場</span>
    </RouterLink>
    <RouterLink to="/screen" active-class="on">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16l-6 7v6l-4 2v-8z" /></svg>
      <span>選股</span>
    </RouterLink>
    <RouterLink to="/stock" active-class="on">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6" /><path d="M20 20l-4.5-4.5" /></svg>
      <span>個股</span>
    </RouterLink>
    <RouterLink to="/paper" :class="{ on: mine }">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0" /></svg>
      <span>我的</span>
      <b v-if="alertCount" class="badge" :aria-label="`${alertCount} 檔該賣`">{{ alertCount }}</b>
    </RouterLink>
  </nav>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useRoute } from "vue-router";
import { getToday } from "./api.js";
import { getFreshness, incompleteText, staleText } from "./freshness.js";
import { badgeCount } from "./site.js";

const route = useRoute();
// 表格多的頁面用寬版；自己的操作、持倉維持手機寬度
const wide = computed(() => route.path === "/" || ["/screen", "/stock", "/exposure"].some((p) => route.path.startsWith(p)));
const mine = computed(() => ["/paper", "/today", "/holdings", "/exposure", "/details"].includes(route.path));

// 「我的」分頁上的數字：有幾檔該賣。和持倉頁一樣只算個股和美股（0050／00631L 的換檔照配法在今天頁算，
// 一直拿的那份 0050 不會被算成該賣）。讀不到就不顯示，不影響其他頁。
const alertCount = ref(0);
onMounted(async () => {
  try { alertCount.value = badgeCount((await getToday()).alerts); } catch { /* 略過 */ }
});

// 全站的資料新鮮度：價格資料過期、有幾天沒收齊，頁首說一聲；資料暫停期間改說暫停公告（staleText）。
// 「今天要做的事」頁有自己更詳細的過期說明。
const fresh = ref(null);
let freshAt = 0;
async function loadFresh(again = false) {
  try { fresh.value = await getFreshness(again); freshAt = Date.now(); } catch { /* 讀不到就不顯示 */ }
}
const freshLines = computed(() => [route.path === "/today" ? "" : staleText(fresh.value), incompleteText(fresh.value)].filter(Boolean));
// 手機分頁常開著好幾天：回到網站時超過 30 分鐘就重抓
function onVisible() { if (document.visibilityState === "visible" && Date.now() - freshAt > 30 * 60_000) loadFresh(true); }
onMounted(() => { loadFresh(); document.addEventListener("visibilitychange", onVisible); });
onUnmounted(() => document.removeEventListener("visibilitychange", onVisible));
</script>

<style scoped>
.tabs { position: fixed; left: 0; right: 0; bottom: 0; z-index: 10; display: flex; justify-content: center;
  height: calc(var(--nav-h) + env(safe-area-inset-bottom)); padding-bottom: env(safe-area-inset-bottom);
  background: color-mix(in srgb, var(--bg) 92%, transparent); backdrop-filter: blur(10px);
  border-top: 1px solid var(--line); }
main.wide { max-width: 1200px; }
.fresh { border-radius: 12px; padding: 10px 14px; margin: 0 0 12px; font-size: 0.9rem; font-weight: 600; line-height: 1.5;
  color: var(--warn); background: color-mix(in srgb, var(--warn) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--warn) 45%, transparent); }
.fresh p { margin: 0; }
.fresh p + p { margin-top: 4px; font-weight: 400; }
.tabs a { position: relative; flex: 1; max-width: 200px; display: flex; flex-direction: column; align-items: center;
  justify-content: center; gap: 3px; color: var(--muted); font-size: 0.75rem; }
.tabs a.on { color: var(--text); font-weight: 600; }
.tabs svg { width: 24px; height: 24px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.badge { position: absolute; top: 6px; left: calc(50% + 6px); min-width: 18px; height: 18px; padding: 0 5px;
  border-radius: 9px; background: var(--warn); color: var(--bg); font-size: 0.7rem; line-height: 18px; text-align: center; }
</style>
