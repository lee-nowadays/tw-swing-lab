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
