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
      drop: maxDrop(a.curve, a.capital),
      vs: a.benchmark || a.return == null || base == null ? null : a.return - base };
  });
}

// 從高點最多跌：每天收盤的淨值和那天以前最高的比，跌最深的那次（和美股那頁 us_mix.worst 同一種算法，起點是本金）。
// 不到兩天、或沒有數字就是 null；一路往上是 0
export function maxDrop(curve, capital = 0) {
  const v = (curve || []).map((p) => p.equity).filter((x) => x != null);
  if (v.length < 2) return null;
  let top = capital || 0, low = 0;
  for (const x of v) {
    top = Math.max(top, x);
    if (top > 0) low = Math.min(low, x / top - 1);
  }
  return low;
}

// 帳戶名稱照意思切開，手機才會在（、＋、、的地方換行，不會斷在詞的中間
export const nameParts = (name) => String(name || "").match(/[＋（]?[^＋（、]+、?|./g) || [];

// 走勢圖（LineBars）要的樣子：幾條線對到同一組日期，哪天沒有那條線的數字就是 null
export function toLines(series) {
  const dates = [...new Set(series.flatMap((s) => s.data.map((p) => p.time)))].sort();
  return { dates, series: series.map((s) => {
    const at = new Map(s.data.map((p) => [p.time, p.value]));
    return { n: s.name, c: s.color.startsWith("--") ? `var(${s.color})` : s.color, dash: s.dashed ? "4 3" : "", v: dates.map((d) => at.get(d) ?? null) };
  }) };
}

// 每天更新時存下來的買賣原因（sim/paper.py、analysis/patterns.py 是鎖住的檔，字不能改）：畫面上換成和別的地方一樣的說法
const SAY = [[/跟規則＋跌深收復/g, "ETF 轉換策略＋跌深反彈"], [/跟規則/g, "ETF 轉換策略"], [/這一份固定拿/g, "長期持有"], [/固定 0050/g, "長期持有 0050"], [/就一直拿著/g, "並長期持有"], [/一直拿/g, "長期持有"],
  [/回到 ETF (換檔)?規則拿 ?/g, "回到 ETF 轉換策略，持有 "], [/ETF (換檔)?規則/g, "ETF 轉換策略"], [/跌深收復/g, "跌深反彈"], [/核心加衛星/g, "核心衛星"], [/新高突破/g, "突破新高"],
  [/以上拿 ?/g, "以上，持有 "], [/先拿 ?/g, "先持有 "], [/拿 (?=現金|\d)/g, "持有 "], [/且帶量/g, "，成交量放大"], [/把比例調回來/g, "再平衡"],
  [/沒有開盤價（停牌），沒買/g, "暫停交易，沒有開盤價，未買進"], [/沒有開盤價（停牌），明天再賣/g, "暫停交易，沒有開盤價，下一個交易日再賣出"], [/型態算出的停損離收盤太遠/g, "停損價距收盤價過遠"], [/，買不到/g, "，未買進"],
  [/，不追/g, "，不追高"], [/開盤就在停損價或更低/g, "開盤價已到停損價或更低"], [/現金不夠買一股/g, "現金不足以買進 1 股"], [/要換掉的那檔還沒賣掉，先不買/g, "原持股尚未賣出，暫不買進"],
  [/停損賣不掉，明天再看/g, "停損未成交，下一個交易日再處理"], [/賣不掉，明天再賣/g, "，未能賣出，下一個交易日再賣出"], [/，沒買/g, "，未買進"], [/的出場規則/g, "的出場條件"],
  [/持有 現金/g, "持有現金"]];
export const plainReason = (s) => SAY.reduce((x, [from, to]) => x.replace(from, to), String(s ?? ""));

const md = (s) => `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`;
// 這個帳戶過去那段是怎麼算的，只說一種：一次補算的那段用還原價（股利算在股價裡），
// 後端那句「舊程式算的，少算股利」講的是另一種情況，不能一起顯示
export function ledgerNoteOf(acc) {
  const b = acc?.backfill;
  if (!b) return acc?.ledger?.text || "";
  const ch = acc.ledger?.changes || [];
  return `${md(b.from)}～${md(b.to)} 是事後補算，用還原股價計算（已含股利），成交價和股數會和當時報價有一點差異；之後每天用實際股價計算。`
    + (ch.length ? `${ch.map(md).join("、")} 改過設定，當天起用新設定計算。` : "");
}
