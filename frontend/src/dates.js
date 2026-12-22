// 日期的寫法：今年只寫「12/22」，其他年寫「2025/6/1」（以前的「26/12/22」容易看成 2022 年）
export function shortDay(s, thisYear = new Date().getFullYear()) {
  if (!s) return "—";
  const [y, m, d] = String(s).slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return String(s);
  return y === thisYear ? `${m}/${d}` : `${y}/${m}/${d}`;
}
// 日期選擇器：不能選今天（台灣時間）以後的日子
export function ymdLocal(ts) {
  const d = new Date(ts);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
