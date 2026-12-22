// 只有一種外觀（使用者 12/22：顏色淡一點、不用深色淺色切換）：柔和的深色。
// Naive UI 的主題和 style.css 的顏色變數同一組；<html data-theme="dark"> 固定。
import { computed } from "vue";

export const isDark = computed(() => true);
if (typeof document !== "undefined") document.documentElement.dataset.theme = "dark";
try { localStorage.removeItem("theme_mode"); } catch { /* 略過 */ }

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
    bodyColor: "#1a1d23", cardColor: "#262a33", modalColor: "#262a33", popoverColor: "#30343e", textColorBase: "#eef0f3", textColor2: "#eef0f3",
    textColor3: "#a7adb7", borderColor: "rgba(255, 255, 255, 0.14)", dividerColor: "rgba(255, 255, 255, 0.10)", errorColor: "#ff7b72",
    warningColor: "#f2b441", successColor: "#3fb950", inputColor: "#1f232a", placeholderColor: "#8b919c",
  },
  Card: lightOverrides.Card,
  DataTable: { thColor: "#262a33", tdColor: "#262a33", thFontWeight: "500", fontSizeSmall: "14px" },
  // segmented：選中那格要看得出來（驗收 1）
  Tabs: { colorSegment: "#30343e", tabColorSegment: "#3c414c", tabTextColorSegment: "#9ba1ab", tabTextColorActiveSegment: "#eceef1", tabFontWeightActive: "600" },
};
