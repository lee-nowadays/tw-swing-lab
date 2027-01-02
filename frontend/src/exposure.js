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

// 錢分在哪些產業：拆開 ETF 之後的每一檔股票照產業加起來（through＝holdings.js 的 lookThrough，indOf(id)＝產業名稱）。
// 除以台股市值，和上面「拆開 ETF，錢押在哪幾檔」同一個分母，才不會一檔股票比它的產業還多；有兩倍的 ETF，加起來會超過 100。拆不開的 ETF、查不到產業的、不到 1% 的都算「其他」（證交所自己也有一類叫「其他」，合在一起），放最後；一個產業都查不到就不列
const NONE = new Set(["ETF", "其他", "其他業"]);
export function industries(through, indOf) {
  const m = new Map();
  let other = through.unknown.reduce((s, x) => s + x.value, 0), total = through.total;
  for (const x of through.items) {
    const k = indOf(x.id);
    if (k && !NONE.has(k)) m.set(k, (m.get(k) || 0) + x.value); else other += x.value;
  }
  if (!total) return [];
  for (const [k, v] of m) if (v / total < 0.01) { other += v; m.delete(k); }
  const out = [...m].map(([ind, v]) => ({ ind, w: (v / total) * 100 })).sort((a, b) => b.w - a.w);
  return other && out.length ? [...out, { ind: "其他", w: (other / total) * 100 }] : out;
}
