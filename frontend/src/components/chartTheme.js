// 圖表讀 CSS 變數的顏色，深色、淺色模式都跟著網站。
export function cssColor(c) {
  if (!c || !c.startsWith("--")) return c;
  return getComputedStyle(document.documentElement).getPropertyValue(c).trim() || "#888";
}

export function baseOptions(height) {
  return {
    height,
    layout: { background: { color: "transparent" }, textColor: cssColor("--muted"), attributionLogo: false },
    grid: { vertLines: { visible: false }, horzLines: { color: cssColor("--line") } },
    rightPriceScale: { borderVisible: false },
    timeScale: { borderVisible: false },
  };
}

// 金額刻度：1 萬以上寫成「1,189 萬」
// 1,000 萬以下帶一位小數（模擬帳戶的淨值在 100 萬上下，刻度才不會一直重複「100 萬」）
export const wan = (v) => (Math.abs(v) >= 1e4
  ? `${(v / 1e4).toLocaleString("zh-TW", { maximumFractionDigits: Math.abs(v) < 1e7 ? 1 : 0, minimumFractionDigits: Math.abs(v) < 1e7 ? 1 : 0 })} 萬`
  : Math.round(v).toLocaleString("zh-TW"));
