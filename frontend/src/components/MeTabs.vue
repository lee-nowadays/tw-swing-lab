<template>
  <nav class="metabs" aria-label="我的">
    <RouterLink v-for="t in tabs" :key="t[0]" :to="t[0]" active-class="on">{{ t[1] }}</RouterLink>
    <!-- 深色／淺色：跟系統、深色、淺色輪流切（存在這台裝置） -->
    <button class="mode" :aria-label="`外觀：${MODE[theme.mode]}，按一下換`" @click="next">{{ MODE[theme.mode] }}</button>
  </nav>
</template>

<script setup>
import { ME_TABS } from "../site.js";
// 「我的」底下的分頁（site.js ME_TABS）：今天要做的事放第一個，接著模擬帳戶、前瞻檢查、持倉、部位分析、策略回測
const tabs = ME_TABS;
import { setMode, theme } from "../theme.js";
const MODE = { auto: "◐ 跟系統", dark: "● 深色", light: "○ 淺色" };
const next = () => setMode({ auto: "dark", dark: "light", light: "auto" }[theme.mode] || "auto");
</script>

<style scoped>
/* 黏在上面、每頁同一個高度（試用回報：上面那塊忽高忽低）；手機放不下就左右滑 */
.metabs { position: sticky; top: 0; z-index: 5; display: flex; gap: 2px; overflow-x: auto; margin: 0 -16px 10px; padding: 6px 12px;
  background: var(--bg); border-bottom: 1px solid var(--line); scrollbar-width: none; }
.metabs::-webkit-scrollbar { display: none; }
.metabs a { padding: 6px 10px; border-radius: 8px; white-space: nowrap; color: var(--muted); font-size: 0.9rem; text-decoration: none; }
.mode { margin-left: auto; flex: none; border: 0; background: none; color: var(--muted); font-size: 0.8rem; padding: 6px 8px; white-space: nowrap; }
.metabs a.on { background: var(--card); color: var(--text); font-weight: 600; box-shadow: 0 0 0 1px var(--line); }
</style>
