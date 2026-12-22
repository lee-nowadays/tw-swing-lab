<template>
  <div class="mebar">
    <nav class="metabs" aria-label="我的">
      <RouterLink v-for="t in tabs" :key="t[0]" :to="t[0]" active-class="on">{{ t[1] }}</RouterLink>
    </nav>
    <!-- 深色／淺色：跟系統、深色、淺色輪流切（存在這台裝置）；固定在右邊，不跟著分頁捲走 -->
    <button class="mode" :aria-label="`外觀：${MODE[theme.mode]}，按一下換`" :title="`外觀：${MODE[theme.mode]}`" @click="next">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a9 9 0 1 0 9 9 7 7 0 0 1-9-9z" /></svg>
    </button>
  </div>
</template>

<script setup>
import { ME_TABS } from "../site.js";
// 「我的」底下的分頁（site.js ME_TABS）：今天要做的事放第一個，接著模擬帳戶、前瞻檢查、持倉、部位分析、策略回測
const tabs = ME_TABS;
import { setMode, theme } from "../theme.js";
const MODE = { auto: "跟系統", dark: "深色", light: "淺色" };
const next = () => setMode({ auto: "dark", dark: "light", light: "auto" }[theme.mode] || "auto");

</script>

<style scoped>
/* 黏在上面、每頁同一個高度；手機放不下就左右滑，右邊淡出提示還有（設計審查 5、6：頁面層用底線分頁） */
.mebar { position: sticky; top: 0; z-index: 5; display: flex; align-items: stretch; margin: 0 -16px 12px; background: var(--bg);
  border-bottom: 1px solid var(--line); }
.metabs { flex: 1; min-width: 0; display: flex; gap: 4px; overflow-x: auto; padding: 0 12px; scrollbar-width: none;
  mask-image: linear-gradient(to right, #000 85%, transparent); -webkit-mask-image: linear-gradient(to right, #000 85%, transparent); }
.metabs::-webkit-scrollbar { display: none; }
.metabs a { display: flex; align-items: center; height: 44px; padding: 0 10px; white-space: nowrap; color: var(--muted);
  font-size: var(--fs-body); text-decoration: none; border-bottom: 2px solid transparent; transition: color 150ms var(--ease); }
.metabs a.on { color: var(--text); font-weight: 600; border-bottom-color: var(--accent); }
.mode { flex: none; width: 44px; border: 0; border-radius: 0; background: none; padding: 0; display: grid; place-items: center; color: var(--muted); }
.mode svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linejoin: round; }
@media (min-width: 900px) { .mebar { margin: 0 -24px 16px; } }
</style>
