// 模擬帳戶頁的畫面資料（純函式，node --test 測）

// 0050 從這個帳戶開始那天算起的報酬。同一天開始就是 0050 帳戶自己的報酬；
// 晚開始的（後來才加的配法）用 0050 淨值線上那天的數字當起點，沒有那天就不比（null）
export function benchReturn(a, bench) {
  if (!a || bench?.return == null) return null;
  if (!a.started_on || !bench.started_on || a.started_on === bench.started_on) return bench.return;
  const base = (bench.curve || []).find((p) => p.date === a.started_on)?.equity;
  return base && bench.equity != null ? bench.equity / base - 1 : null;
}

// 走勢圖的 0050 線：晚開始的帳戶，0050 也從那天、同樣的本金畫起，終點才會和「比 0050」說的一樣；沒有那天就不畫
export function benchCurve(a, bench) {
  const curve = bench?.curve || [];
  if (!a?.started_on || !bench?.started_on || a.started_on === bench.started_on) return curve;
  const base = curve.find((p) => p.date === a.started_on)?.equity;
  const k = a.capital / base;
  return k > 0 ? curve.filter((p) => p.date >= a.started_on).map((p) => ({ ...p, equity: p.equity * k })) : [];
}

// 以前選的開始日期，太早的現在不收：先填著的話，只改本金也會存不了
export const startPrefill = (c) => (c.start_on && !(c.start_on < c.earliest_start) ? c.start_on : null);

// 狀態卡的表：每個帳戶都列（持股剛好一樣的也列，數字可能相同），最後一列是一直拿 0050 的基準
export function accountRows(accounts) {
  const all = accounts || [];
  const bench = all.find((a) => a.benchmark);
  return [...all.filter((a) => !a.benchmark), ...(bench ? [bench] : [])].map((a) => {
    const base = benchReturn(a, bench);
    return { ...a,
      pnl: a.equity != null && a.capital ? a.equity - a.capital : null,
      vs: a.benchmark || a.return == null || base == null ? null : a.return - base };
  });
}

const md = (s) => `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`;
// 這個帳戶過去那段是怎麼算的，只說一種：一次補算的那段用還原價（股利算在股價裡），
// 後端那句「舊程式算的，少算股利」講的是另一種情況，不能一起顯示
export function ledgerNoteOf(acc) {
  const b = acc?.backfill;
  if (!b) return acc?.ledger?.text || "";
  const ch = acc.ledger?.changes || [];
  return `${md(b.from)}～${md(b.to)} 是一次補算的，用還原價（股利算在股價裡），成交價和股數跟當時的報價會有差；之後每天照實際價格算。`
    + (ch.length ? `${ch.map(md).join("、")} 換過設定，數字從那天起照新的算。` : "");
}
