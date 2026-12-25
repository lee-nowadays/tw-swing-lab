// 儀表板共用的數字格式。數字已經是「%」或「億」，不用再乘 100。
export const N = (x, d = 1) =>
  x == null || Number.isNaN(x) ? "—" : Number(x).toLocaleString("zh-TW", { minimumFractionDigits: d, maximumFractionDigits: d }).replace("-", "−");
// 四捨五入之後是 0 的不寫正負（−0.04 寫一位小數是 0.0，不是 −0.0）
export const S = (x, d = 1) => (x == null || Number.isNaN(x) ? "—" : Number(Number(x).toFixed(d)) === 0 ? N(0, d) : (x > 0 ? "+" : "") + N(x, d));
// 台股習慣：紅漲綠跌（.pos 紅、.neg 綠，定義在 style.css）
export const cls = (x) => (x == null || x === 0 ? "" : x > 0 ? "pos" : "neg");
export const last = (a) => {
  if (!a) return null;
  for (let i = a.length - 1; i >= 0; i--) if (a[i] != null) return a[i];
  return null;
};
export const md = (s) => (s ? `${+s.slice(5, 7)}/${+s.slice(8, 10)}` : "");
export const stock = (x) => `${x.id} ${x.name}`;
