<template>
  <!-- 整個網站用 Naive UI 的元件（使用者 12/22 選的），深色淺色跟 theme.js 同一個開關 -->
  <NConfigProvider :theme="isDark ? darkTheme : null" :theme-overrides="isDark ? darkOverrides : lightOverrides"
    :locale="zhTW" :date-locale="dateZhTW">
  <NGlobalStyle />
  <NDialogProvider><NMessageProvider>
  <main>
    <MarketBar />
    <!-- 後端在睡覺時先顯示這台裝置上次存的數字，醒來後自動換成最新的（使用者 12/23） -->
    <p v-if="offline" class="waking warn" role="status">離線中，{{ savedText ? `現在看到的是 ${savedText} 的數字，` : "" }}不能改持倉。</p>
    <p v-else-if="live.waking && savedText" class="waking" role="status">先顯示上次的數字（{{ savedText }}），網站後端正在醒來，好了會自動更新。</p>
    <!-- 等完還是連不上：這行留著，不然舊數字看起來像最新的 -->
    <p v-else-if="live.failed && savedText" class="waking warn" role="status">連不上網站，現在看到的是 {{ savedText }} 的數字。<button type="button" class="linkbtn" @click="retryOld">再試一次</button></p>
    <p v-else-if="live.freshReady" class="waking" role="status">最新的數字到了。<button type="button" class="linkbtn" @click="useFresh">更新畫面</button></p>
    <!-- 這一頁的程式出錯（多半是少一塊資料）：以前整頁空白，也沒有字 -->
    <div v-if="broken" class="card error" role="alert">這一頁出錯了　<NButton size="small" @click="again">再試一次</NButton></div>
    <VoiceWaiting />
    <RouterView :key="freshKey" />
  </main>
  <nav class="tabs" aria-label="頁面">
    <RouterLink :to="homeOf(market.cur)" :class="{ on: route.path === homeOf(market.cur) }">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 20h18M6 16l4-5 3 3 5-7" /></svg>
      <span>市場</span>
    </RouterLink>
    <RouterLink :to="screenOf(market.cur)" :class="{ on: route.path === screenOf(market.cur) }">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16l-6 7v6l-4 2v-8z" /></svg>
      <span>選股</span>
    </RouterLink>
    <RouterLink :to="stockOf(market.cur)" :class="{ on: route.path.startsWith(stockOf(market.cur)) }">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6" /><path d="M20 20l-4.5-4.5" /></svg>
      <span>個股</span>
    </RouterLink>
    <RouterLink :to="ME_HOME" :class="{ on: mine }">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0" /></svg>
      <span>我的</span>
      <b v-if="todoCount" class="badge" :aria-label="`今天有 ${todoCount} 件事要你看`">{{ todoCount }}</b>
    </RouterLink>
  </nav>
  </NMessageProvider></NDialogProvider>
  </NConfigProvider>
</template>

<script setup>
import { computed, onErrorCaptured, onMounted, ref, watch } from "vue";
import { forgetOld, live, markAsleep, resetCaches, retryOld, shownAt } from "./api.js";
import { editing } from "./fields.js";
import { saveNow, settings } from "./settings.js";
import { useRoute } from "vue-router";
import MarketBar from "./components/MarketBar.vue";
import VoiceWaiting from "./components/VoiceWaiting.vue";
import { homeOf, market, screenOf, stockOf } from "./market.js";
import { CLAUDE_TABS, ME_HOME, ME_TABS, badgeCount } from "./site.js";
import { loadTodo } from "./todo.js";
import { moneyRev } from "./moneystore.js";
import { NButton, NConfigProvider, NDialogProvider, NGlobalStyle, NMessageProvider, autoCompleteDark, buttonDark, checkboxDark, createTheme,
  datePickerDark, dateZhTW, dialogDark, inputDark, inputNumberDark, messageDark, popconfirmDark, radioDark, selectDark, tableDark, tagDark, internalSelectionDark,
  tabsDark, zhTW, commonDark } from "naive-ui";
// 只帶網站有用到的元件的深色樣式（整包 darkTheme 太大，手機載入慢）
const darkTheme = { ...createTheme([autoCompleteDark, buttonDark, checkboxDark, datePickerDark, dialogDark, inputDark, inputNumberDark,
  messageDark, popconfirmDark, radioDark, selectDark, tableDark, tabsDark, tagDark, internalSelectionDark]), name: "dark", common: commonDark };
import { darkOverrides, isDark, lightOverrides } from "./theme.js";

const route = useRoute();
// 每一頁同一個寬度（使用者 12/22：畫面寬度不一致）
const mine = computed(() => [...ME_TABS, ...CLAUDE_TABS].some((t) => t[0] === route.path));

// 「我的」分頁上的數字：今天有幾件事要你看（site.js todayTodo：登記持股、停損價、風險線）。
// 網站不對你的真錢出買賣提醒，所以不再算幾檔要賣。讀不到就不顯示，不影響其他頁。
const todoCount = ref(0);
async function countTodo() {
  try { const t = await loadTodo(); if (t) todoCount.value = badgeCount(t); } catch { /* 略過 */ }
}
onMounted(countTodo);
onMounted(() => window.addEventListener("api-fresh", countTodo));
// 按了「台股都登記完了」紅點馬上跟著變（以前要重新整理）
watch(() => [settings.holdings_done, moneyRev.n], countTodo);

// 資料過期、沒收齊的提示放在「今天要做的事」標題下一行小字，不再在每頁最上面放橘色橫條（使用者 12/22：不要這條）
const freshKey = ref(0);
// 最新的數字回來了：正在打字、或有表單開著（fields.js editing；收起鍵盤、點月曆時游標不在欄位裡）就不要重畫
// （會清掉填到一半的表單），改成讓人自己按
onMounted(() => window.addEventListener("api-fresh", () => {
  if (editing.n > 0 || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "")) live.freshReady = true;
  else useFresh();
}));
// 換頁時新的那頁自己會抓最新的，這兩行就不用留著；上一頁出錯的話，新的那頁重新來過
watch(() => route.path, () => { live.freshReady = false; forgetOld(); if (broken.value) useFresh(); });
// 離線時改的設定：連回來、或 App 從背景回來就補送
const resend = () => { if (settings.unsaved) saveNow(); };
const offline = ref(!navigator.onLine);
onMounted(() => {
  window.addEventListener("offline", () => { offline.value = true; });
  window.addEventListener("online", () => { offline.value = false; retryOld(); resend(); });
});
function useFresh() { live.freshReady = false; broken.value = false; freshKey.value += 1; }
// 只管畫不出來的（setup、畫面、更新；上線版的代號是 0、1、15）：按了按鈕才出的錯，畫面還在。沒有攔下來，錯誤照樣寫在 console
const broken = ref(false);
onErrorCaptured((e, who, info) => { if (/^(setup function|render function|component update)$|#runtime-(0|1|15)$/.test(info)) broken.value = true; });
function again() { resetCaches(); useFresh(); }
// 手機 App 從背景回來（12/23 審查：只有今天頁會重抓，其他頁停在舊的數字）：離開超過 10 分鐘就整頁重抓
let hiddenAt = 0;
onMounted(() => document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") { hiddenAt = Date.now(); return; }
  resend();
  if (!hiddenAt || Date.now() - hiddenAt < 10 * 60 * 1000) return;
  hiddenAt = 0;
  markAsleep();
  resetCaches();
  window.dispatchEvent(new Event("api-fresh"));
}));
// 這一頁現在看到的是哪時的數字。別頁的、紅點在背景讀的不算：這一頁還在轉圈，就不能說「先顯示上次的數字」
const savedText = computed(() => {
  const at = shownAt(route.path);
  if (!(at > 1e12)) return at ? "上次" : ""; // 有存、但不知道哪時存的
  const d = new Date(at);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
});
</script>

<style scoped>
.tabs { position: fixed; left: 0; right: 0; bottom: 0; z-index: 10; display: flex; justify-content: center;
  height: calc(var(--nav-h) + env(safe-area-inset-bottom)); padding-bottom: env(safe-area-inset-bottom);
  background: color-mix(in srgb, var(--bg) 92%, transparent); backdrop-filter: blur(10px);
  border-top: 1px solid var(--line); }
.tabs a { position: relative; flex: 1; max-width: 300px; display: flex; flex-direction: column; align-items: center;
  justify-content: center; gap: 3px; color: var(--muted); font-size: var(--fs-micro); }
.tabs a.on { color: var(--text); font-weight: 600; }
/* 選中的那格：圖示後面一塊淡底（設計審查 5） */
.tabs a svg { padding: 2px 16px; box-sizing: content-box; border-radius: 14px; transition: background-color 150ms var(--ease); }
.tabs a.on svg { background: var(--card-2); }
/* 寬螢幕：導覽改成左邊一直欄，不再把底部那排拉到 1280 寬 */
@media (min-width: 900px) {
  .tabs { top: 0; right: auto; width: 72px; height: auto; flex-direction: column; justify-content: flex-start; gap: 8px;
    padding: 16px 0; border-top: 0; border-right: 1px solid var(--line); }
  .tabs a { flex: 0 0 64px; max-width: none; }
  .badge { top: 2px; }
}
.tabs svg { width: 24px; height: 24px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.badge { position: absolute; top: 6px; left: calc(50% + 6px); min-width: 18px; height: 18px; padding: 0 5px;
  border-radius: 9px; background: var(--warn); color: var(--bg); font-size: var(--fs-micro); line-height: 18px; text-align: center; }
.linkbtn { border: 0; background: none; color: var(--accent); padding: 0 4px; font: inherit; cursor: pointer; }
.waking { margin: 0 0 10px; padding: 8px 12px; border-radius: var(--r-inner); background: var(--card-2); color: var(--muted);
  font-size: var(--fs-small); }
.waking.warn { color: var(--warn); }
</style>
