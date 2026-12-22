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
    fontFamily: font, primaryColor: "#1f4fd6", primaryColorHover: "#3461e0", primaryColorPressed: "#1a42b4", primaryColorSuppl: "#3461e0",
    borderRadius: "10px", borderRadiusSmall: "8px", fontSize: "15px", fontSizeMedium: "15px", fontSizeSmall: "13px", heightMedium: "44px", heightSmall: "32px",
    bodyColor: "#f2f3f5", cardColor: "#ffffff", textColorBase: "#14171f", textColor2: "#14171f", textColor3: "#5b6270", borderColor: "#e3e5ea",
    dividerColor: "#e3e5ea", errorColor: "#c8231e", warningColor: "#a34a00", successColor: "#0e7a3a", inputColor: "#ffffff",
  },
  Card: { borderRadius: "16px", paddingMedium: "16px" },
  DataTable: { thColor: "#ffffff", tdColor: "#ffffff", thFontWeight: "500", fontSizeSmall: "14px" },
  Tabs: { colorSegment: "#eef0f3", tabColorSegment: "#ffffff", tabFontWeightActive: "600" },
};
export const darkOverrides = {
  common: {
    ...lightOverrides.common, primaryColor: "#7aa7ff", primaryColorHover: "#9dbdff", primaryColorPressed: "#5b8ef5", primaryColorSuppl: "#9dbdff",
    bodyColor: "#0b0d11", cardColor: "#15171c", modalColor: "#15171c", popoverColor: "#1c1f26", textColorBase: "#eceef1", textColor2: "#eceef1",
    textColor3: "#9ba1ab", borderColor: "rgba(255, 255, 255, 0.12)", dividerColor: "rgba(255, 255, 255, 0.08)", errorColor: "#ff7b72",
    warningColor: "#f2b441", successColor: "#3fb950", inputColor: "#1c1f26",
  },
  Card: lightOverrides.Card,
  DataTable: { thColor: "#15171c", tdColor: "#15171c", thFontWeight: "500", fontSizeSmall: "14px" },
  // segmented：選中那格要看得出來（驗收 1）
  Tabs: { colorSegment: "#1c1f26", tabColorSegment: "#2c313b", tabTextColorSegment: "#9ba1ab", tabTextColorActiveSegment: "#eceef1", tabFontWeightActive: "600" },
};
export const modeOf = computed(() => theme.mode);
