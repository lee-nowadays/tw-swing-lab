// 表格排序（SortTable 用）：dir 1 由小到大、-1 由大到小；沒資料的不管哪個方向都放最後
const empty = (x) => x == null || x === "" || Number.isNaN(x);
export function sortRows(rows, col, dir) {
  const v = (r) => { const x = col.g(r); return typeof x === "boolean" ? +x : x; };
  const cmp = col.s ? (a, b) => String(a).localeCompare(String(b), "zh-TW") : (a, b) => a - b;
  return rows.map((r) => [v(r), r]).sort(([a], [b]) => (empty(a) || empty(b) ? empty(a) - empty(b) : dir * cmp(a, b))).map((x) => x[1]);
}
// 手機一次只看得到四五欄：照哪一欄排的（keys，可以帶相關的一起），就放到收盤旁邊，不然看起來像亂排。
// 沒有收盤的表放在第一個數字欄；本來就在最前面兩欄的不動
export function bringFront(cols, keys) {
  const picked = keys.map((k) => cols.find((c) => c.k === k)).filter(Boolean);
  if (picked.every((c) => cols.indexOf(c) <= 4)) return cols;
  const rest = cols.filter((c) => !picked.includes(c)), close = rest.findIndex((c) => c.k === "c");
  const at = close >= 0 ? close + 1 : rest.findIndex((c) => !c.l);
  return [...rest.slice(0, at), ...picked.map((c) => ({ ...c, more: false })), ...rest.slice(at)];
}
