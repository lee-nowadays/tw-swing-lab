<template>
  <!-- 整個網站用 Naive UI 的元件（使用者 12/22 選的），深色淺色跟 theme.js 同一個開關 -->
  <NConfigProvider :theme="isDark ? darkTheme : null" :theme-overrides="isDark ? darkOverrides : lightOverrides"
    :locale="zhTW" :date-locale="dateZhTW">
  <NGlobalStyle />
  <NDialogProvider><NMessageProvider>
  <main>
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
    <RouterLink :to="ME_HOME" :class="{ on: mine }">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0" /></svg>
      <span>我的</span>
      <b v-if="todoCount" class="badge" :aria-label="`今天有 ${todoCount} 件事要你看`">{{ todoCount }}</b>
    </RouterLink>
    <!-- 深色／淺色：跟系統、深色、淺色輪流切（存在這台裝置）；放在底下，每一頁都按得到 -->
    <button class="mode" :aria-label="`外觀：${MODE[theme.mode]}，按一下換`" @click="nextMode">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a9 9 0 1 0 9 9 7 7 0 0 1-9-9z" /></svg>
      <span>{{ MODE[theme.mode] }}</span>
    </button>
  </nav>
  </NMessageProvider></NDialogProvider>
  </NConfigProvider>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { ME_HOME, ME_TABS, badgeCount } from "./site.js";
import { loadTodo } from "./todo.js";
import { NConfigProvider, NDialogProvider, NGlobalStyle, NMessageProvider, autoCompleteDark, buttonDark, checkboxDark, createTheme,
  datePickerDark, dateZhTW, dialogDark, inputDark, inputNumberDark, messageDark, popconfirmDark, radioDark, selectDark, tableDark,
  tabsDark, zhTW, commonDark } from "naive-ui";
// 只帶網站有用到的元件的深色樣式（整包 darkTheme 太大，手機載入慢）
const darkTheme = { ...createTheme([autoCompleteDark, buttonDark, checkboxDark, datePickerDark, dialogDark, inputDark, inputNumberDark,
  messageDark, popconfirmDark, radioDark, selectDark, tableDark, tabsDark]), name: "dark", common: commonDark };
import { darkOverrides, isDark, lightOverrides, setMode, theme } from "./theme.js";
const MODE = { auto: "跟系統", dark: "深色", light: "淺色" };
const nextMode = () => setMode({ auto: "dark", dark: "light", light: "auto" }[theme.mode] || "auto");

const route = useRoute();
// 每一頁同一個寬度（使用者 12/22：畫面寬度不一致）
const mine = computed(() => ME_TABS.some((t) => t[0] === route.path));

// 「我的」分頁上的數字：今天有幾件事要你看（site.js todayTodo：登記持股、舊配法說明、前瞻檢查碰到條件）。
// 網站不對你的真錢出買賣提醒，所以不再算幾檔要賣。讀不到就不顯示，不影響其他頁。
const todoCount = ref(0);
onMounted(async () => {
  try { todoCount.value = badgeCount(await loadTodo()); } catch { /* 略過 */ }
});

// 資料過期、沒收齊的提示放在「今天要做的事」標題下一行小字，不再在每頁最上面放橘色橫條（使用者 12/22：不要這條）
</script>

<style scoped>
.tabs { position: fixed; left: 0; right: 0; bottom: 0; z-index: 10; display: flex; justify-content: center;
  height: calc(var(--nav-h) + env(safe-area-inset-bottom)); padding-bottom: env(safe-area-inset-bottom);
  background: color-mix(in srgb, var(--bg) 92%, transparent); backdrop-filter: blur(10px);
  border-top: 1px solid var(--line); }
.tabs .mode { flex: 0 0 64px; border: 0; background: none; border-radius: 0; padding: 0; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 3px; color: var(--muted); font-size: 0.7rem; }
.tabs .mode svg { width: 20px; height: 20px; }
.tabs a { position: relative; flex: 1; max-width: 300px; display: flex; flex-direction: column; align-items: center;
  justify-content: center; gap: 3px; color: var(--muted); font-size: 0.75rem; }
.tabs a.on { color: var(--text); font-weight: 600; }
.tabs svg { width: 24px; height: 24px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.badge { position: absolute; top: 6px; left: calc(50% + 6px); min-width: 18px; height: 18px; padding: 0 5px;
  border-radius: 9px; background: var(--warn); color: var(--bg); font-size: 0.7rem; line-height: 18px; text-align: center; }
</style>
