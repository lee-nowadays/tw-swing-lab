// 表格排序（SortTable 用）：dir 1 由小到大、-1 由大到小；沒資料的不管哪個方向都放最後
const empty = (x) => x == null || x === "" || Number.isNaN(x);
export function sortRows(rows, col, dir) {
  const v = (r) => { const x = col.g(r); return typeof x === "boolean" ? +x : x; };
  const cmp = col.s ? (a, b) => String(a).localeCompare(String(b), "zh-TW") : (a, b) => a - b;
  return rows.map((r) => [v(r), r]).sort(([a], [b]) => (empty(a) || empty(b) ? empty(a) - empty(b) : dir * cmp(a, b))).map((x) => x[1]);
}
