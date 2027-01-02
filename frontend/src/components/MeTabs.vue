<template>
  <div class="mebar">
    <nav ref="bar" class="metabs" :class="{ more }" aria-label="我的" @scroll.passive="measure">
      <RouterLink v-for="t in tabs" :key="t[0]" :to="t[0]" active-class="on">{{ t[1] }}</RouterLink>
    </nav>
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from "vue";
import { full } from "../full.js";
import { CLAUDE_TABS, ME_TABS } from "../site.js";
// 「我的」底下的分頁（site.js ME_TABS）：今天放第一個，接著模擬帳戶、隔日沖、持倉、資產、部位分析
const tabs = full.on ? [...ME_TABS, ...CLAUDE_TABS] : ME_TABS;
// 放不下時：選中的那個捲進畫面；右邊還有才淡出（以前固定淡出，最後一個選中也看不清楚）
const bar = ref(null);
const more = ref(false);
function measure() { const b = bar.value; if (b) more.value = b.scrollLeft + b.clientWidth < b.scrollWidth - 2; }
onMounted(() => {
  const b = bar.value, on = b.querySelector(".on");
  if (on) b.scrollLeft = on.offsetLeft - (b.clientWidth - on.offsetWidth) / 2;
  measure();
  window.addEventListener("resize", measure);
});
onUnmounted(() => window.removeEventListener("resize", measure));
</script>

<style scoped>
/* 黏在上面、每頁同一個高度；手機放不下就左右滑，右邊淡出提示還有（設計審查 5、6：頁面層用底線分頁） */
.mebar { position: sticky; top: var(--mkt-h); z-index: 5; display: flex; align-items: stretch; margin: 0 -16px 12px; background: var(--bg);
  border-bottom: 1px solid var(--line); }
.metabs { flex: 1; min-width: 0; display: flex; gap: 4px; overflow-x: auto; padding: 0 12px; scrollbar-width: none; }
.metabs.more { mask-image: linear-gradient(to right, #000 85%, transparent); -webkit-mask-image: linear-gradient(to right, #000 85%, transparent); }
.metabs::-webkit-scrollbar { display: none; }
.metabs a { display: flex; align-items: center; height: 44px; padding: 0 10px; white-space: nowrap; color: var(--muted);
  font-size: var(--fs-body); text-decoration: none; border-bottom: 2px solid transparent; transition: color 150ms var(--ease); }
.metabs a.on { color: var(--text); font-weight: 600; border-bottom-color: var(--accent); }
/* 第一個分頁的字和頁面標題對齊（設計審查 r12-11） */
.metabs { padding: 0 12px 0 16px; }
.metabs a:first-child { padding-left: 4px; min-width: 44px; }
@media (max-width: 480px) { .metabs { gap: 0; } .metabs a { padding: 0 7px; } }
@media (min-width: 900px) { .mebar { margin: 0 -24px 16px; } .metabs { padding-left: 24px; } }
</style>
