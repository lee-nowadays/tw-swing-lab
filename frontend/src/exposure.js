// 部位分析：照權重平均。沒有這個數字的持股（剛上市、停牌）不當成 0，只除以有數字的權重，missing 說出缺哪幾檔。
export function weighted(rows, value) {
  let sum = 0, w = 0;
  const missing = [];
  for (const x of rows) {
    if (!x.w) continue; // 沒有收盤價的，總額那格已經說了
    const v = value(x);
    if (v == null) { missing.push(x.id); continue; }
    sum += v * x.w;
    w += x.w;
  }
  return { v: w ? sum / w : null, missing };
}
