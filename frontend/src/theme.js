// 深色／淺色：跟手機或電腦的設定走，也可以自己選（存在這台裝置）。
// Naive UI 的主題和 style.css 的顏色變數（:root[data-theme]）同一個開關。
import { computed, reactive, watchEffect } from "vue";

const KEY = "theme_mode";
const mq = typeof window !== "undefined" && window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
export const theme = reactive({
  mode: (typeof localStorage !== "undefined" && localStorage.getItem(KEY)) || "auto", // auto | dark | light
  systemDark: !!mq?.matches,
});
mq?.addEventListener?.("change", (e) => { theme.systemDark = e.matches; });
export const isDark = computed(() => (theme.mode === "auto" ? theme.systemDark : theme.mode === "dark"));
export function setMode(m) {
  theme.mode = m;
  try { localStorage.setItem(KEY, m); } catch { /* 略過 */ }
}
if (typeof document !== "undefined") {
  watchEffect(() => { document.documentElement.dataset.theme = isDark.value ? "dark" : "light"; });
}

// 跟 style.css 同一組顏色：藍＝重點，紅漲綠跌只用在數字上
const font = '-apple-system, BlinkMacSystemFont, "Noto Sans TC", "PingFang TC", "Microsoft JhengHei", sans-serif';
export const lightOverrides = {
  common: {
    fontFamily: font, primaryColor: "#1d4ed8", primaryColorHover: "#2563eb", primaryColorPressed: "#1e40af", primaryColorSuppl: "#2563eb",
    borderRadius: "10px", borderRadiusSmall: "8px", fontSize: "15px", fontSizeMedium: "15px", heightMedium: "40px",
    bodyColor: "#f6f7f9", cardColor: "#ffffff", textColorBase: "#1d2330", borderColor: "#e5e7eb", dividerColor: "#e5e7eb",
    errorColor: "#c62828", warningColor: "#b45309", successColor: "#15803d",
  },
  Card: { borderRadius: "14px", paddingMedium: "16px" },
  DataTable: { thColor: "#ffffff", tdColor: "#ffffff", thFontWeight: "500", fontSizeSmall: "14px" },
};
export const darkOverrides = {
  common: {
    ...lightOverrides.common, primaryColor: "#60a5fa", primaryColorHover: "#93c5fd", primaryColorPressed: "#3b82f6", primaryColorSuppl: "#93c5fd",
    bodyColor: "#0f1115", cardColor: "#181b22", modalColor: "#181b22", popoverColor: "#20242d", textColorBase: "#e8eaed",
    borderColor: "#2a2f3a", dividerColor: "#2a2f3a", errorColor: "#ff6b6b", warningColor: "#fbbf24", successColor: "#4ade80",
  },
  Card: lightOverrides.Card,
  DataTable: { thColor: "#181b22", tdColor: "#181b22", thFontWeight: "500", fontSizeSmall: "14px" },
};
export const modeOf = computed(() => theme.mode);
