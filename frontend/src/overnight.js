// 隔日沖（紙上記錄）放進模擬帳戶頁的畫面資料（純函式，node --test 測）。資料從 /api/overnight，規則寫死在 docs/overnight.md。
// 它不是 /api/paper 的帳戶：選到它只換畫面，不存進 /paper 的設定。
export const ID = "overnight";

// 名稱後面的小標籤：一直看得出來它是紙上記錄、還沒證實
const TAG = { passed: "過關", failed: "沒過", stopped: "已停", unclear: "筆數不夠" };

// 狀態卡的那一列，欄位和 accountRows 的一樣：同樣的本金乘報酬；比 0050＝減掉同一天開始的 0050。讀不到就沒有這一列
export function overnightRow(o, capital) {
  if (!o?.main) return null;
  const waiting = o.state === "waiting" || !o.start_on;
  const ret = waiting ? null : o.main.return ?? null, base = o.hold0050?.return;
  return { id: ID, name: o.name || "隔日沖", tag: TAG[o.state] || "還沒證實", waiting, started_on: waiting ? null : o.start_on, return: ret,
    pnl: ret == null || !capital ? null : ret * capital, vs: ret == null || base == null ? null : ret - base };
}

// 放在 0050 基準的前面，跟其他策略排在一起
export function withOvernight(rows, row) {
  if (!row) return rows;
  const i = rows.findIndex((a) => a.benchmark);
  return i < 0 ? [...rows, row] : [...rows.slice(0, i), row, ...rows.slice(i)];
}

// 走勢線：同樣的本金從開始日畫起；少於兩天不畫
export function overnightSeries(o, capital) {
  const line = (c) => (c || []).filter((p) => p.ret != null).map((p) => ({ time: p.date, value: capital * (1 + p.ret) }));
  const main = line(o?.main?.curve), hold = line(o?.hold0050?.curve);
  if (main.length < 2) return [];
  return [...(hold.length > 1 ? [{ name: "0050", color: "--off", data: hold }] : []), { name: o.name || "隔日沖", color: "--on", data: main }];
}

// 一天一列（最新的在前）。沒有買賣的那幾天也列，text 說那天怎麼了；有買的 text 是空的、列買價賣價
export function overnightDays(rows) {
  return (rows || []).map((r, i) => {
    const traded = r.buy != null && r.status !== "not_filled", forced = traded && r.sell_at === "forced";
    const next = rows[i - 1]?.date; // 下一個交易日：不是那天賣的才寫是哪天賣的
    return { ...r, traded, forced, late: !!(traded && !forced && r.sell != null && next && r.sell_date > next),
      text: traded ? "" : { none: "不買", not_filled: "鎖漲停，沒買到", held: "前一檔還沒賣掉，不買", missed: "漏記" }[r.status] || r.reason || "—" };
  });
}

// 成本換個算法差多少：第一列是現在的算法，其他照後端給的
export function compareRows(o) {
  const main = o?.main;
  return main?.avg_net == null ? [] : [{ id: "main", name: "現在的算法", avg_net: main.avg_net, return: main.return },
    ...(o.compare || []).map((x) => (x.id === "slip2" ? { ...x, name: "買賣價各再差 0.1%" } : x))]; // 「每邊」看不懂是哪兩邊
}
