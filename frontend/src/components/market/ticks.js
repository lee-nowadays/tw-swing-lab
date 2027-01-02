import { md } from "./fmt.js";

// 座標軸刻度：回 { ticks 刻度的值, digits 要寫幾位小數 }。
// 小數位數照刻度的間隔定：間隔 2.5 要一位、0.25 要兩位，不然 252.5 會寫成 253
export function axisTicks(lo, hi) {
  const step0 = (hi - lo || 1) / 4, mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= step0);
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) ticks.push(+v.toFixed(6) || 0); // 加到 0 附近可能是 -0，會寫成「−0」
  let digits = 0;
  while (digits < 6 && Math.abs(step - +step.toFixed(digits)) > 1e-9) digits += 1;
  return { ticks, digits };
}

// 倍數刻度（LineBars 的 log）：賺賠 % → 對數。賠一半和賺一倍離 0 一樣遠
export const growth = (v) => Math.log(Math.max(1 + v / 100, 0.001));
export const growthTicks = (lo, hi) => ({ ticks: (hi < growth(350) ? [-75, -50, -25, 0, 50, 100, 200, 300] : [-75, -50, 0, 100, 300, 700, 1500, 3100, 6300]).filter((v) => growth(v) >= lo && growth(v) <= hi), digits: 0 });
// 幾條線裡離 y 最近的是第幾條；那一天都沒資料就是 null
export function closest(ys, y) {
  let at = null;
  ys.forEach((v, i) => { if (v != null && (at == null || Math.abs(v - y) < Math.abs(ys[at] - y))) at = i; });
  return at;
}
// 數字框放在手指旁邊（左半邊放右邊、右半邊放左邊），碰到圖的邊就停在邊上，不會切掉。at 手指、tip 框寬、w 圖寬
export const tipLeft = (at, tip, w) => Math.max(0, Math.min(w - tip, at > w / 2 ? at - 12 - tip : at + 12));
// 日期刻度：第一個和跨年的那一個加上年份（使用者 12/23：一年的圖頭尾都是 12/x，分不出哪一年）。
// 年份寫四位（26/1/15 會看成 2026 年 1 月或 1/15），放不下才縮成兩位。xs 是每一格的位置：頭靠左、尾靠右、中間置中
// 頭尾不到兩個月的圖（隔日沖剛開始那幾天）不會分不出哪一年，只寫月日
export function dayTicks(days, xs) {
  if ((Date.parse(days.at(-1)) - Date.parse(days[0])) / 864e5 < 60) return days.map((d) => md(d));
  const text = (cut) => days.map((d, k) => (d.length >= 10 && (k === 0 || days[k - 1].slice(0, 4) !== d.slice(0, 4)) ? `${d.slice(cut, 4)}/${md(d)}` : md(d)));
  const long = text(0), wide = long.map((t) => t.length * 6.2);
  const from = (k) => xs[k] - (k === 0 ? 0 : k === days.length - 1 ? wide[k] : wide[k] / 2);
  return long.every((_, k) => !k || from(k) - from(k - 1) - wide[k - 1] >= 10) ? long : text(2);
}
