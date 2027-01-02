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
