// 「今天要投入的錢，照規則會怎麼分」（使用者 12/22：我今天只負責丟錢，你要告訴我哪些值得嘗試）
// 純計算：照三種配法把這筆錢分到 0050／00631L，算大約幾股、手續費、回測最慘跌幅換成金額。
// 只是規則算出來的分法和過去的數字，不是買進建議；網站不下單。
export { FEE_RATE } from "./fees.js";
import { FEE_RATE, fee as feeOf } from "./fees.js";

export function buyFee(shares, px, discount = 0.6) {
  if (!(shares > 0) || !(px > 0)) return 0;
  return feeOf(shares * px, shares, discount);
}
// 這筆錢扣掉手續費能買幾股（零股也算）
export function sharesWith(money, px, discount = 0.6) {
  if (!(money > 0) || !(px > 0)) return 0;
  let n = Math.floor(money / (px * (1 + FEE_RATE * (discount || 1))));
  while (n > 0 && n * px + buyFee(n, px, discount) > money) n -= 1;
  return n;
}

const PLANS = [
  { key: "hold0050", name: "一直拿 0050", split: (t) => [["0050", 1]] },
  { key: "all", name: "全部照 ETF 換檔規則", split: (t) => [[t, 1]] },
  { key: "half", name: "一半 0050、一半照規則", split: (t) => (t === "0050" ? [["0050", 1]] : [["0050", 0.5], [t, 0.5]]) },
];

// budget：這次要投入的錢；px：{ "0050": 收盤, "00631L": 收盤 }；target：ETF 換檔規則現在拿哪一檔；stats：plans.json 的 plans
export function investPlans(budget, { px = {}, target = null, discount = 0.6, stats = {} } = {}) {
  if (!(budget > 0)) return [];
  return PLANS.filter((p) => p.key === "hold0050" || target).map((p) => {
    const lines = p.split(target).map(([id, w]) => {
      const price = px[id];
      const shares = sharesWith(budget * w, price, discount);
      const fee = buyFee(shares, price, discount);
      return { id, price, shares, cost: shares * price + fee, fee };
    });
    const spent = lines.reduce((s, l) => s + l.cost, 0);
    const st = stats[p.key];
    const dd = st?.all?.max_drawdown;
    return {
      key: p.key, name: p.name, lines, spent, left: Math.round(budget) - Math.round(spent), missing: lines.some((l) => !(l.price > 0)),
      cagr: st?.all?.cagr ?? null, dd: dd ?? null, ddMoney: dd != null ? Math.round(budget * Math.abs(dd)) : null,
      worstYear: st?.worst_year || null,
      worstWindows: st?.worst_windows || null,
    };
  });
}
// 買到的東西一樣的配法併成一張（使用者 12/22：三張一模一樣看不出用意；規則保守時三種都是買 0050）
export function groupSame(cards) {
  const out = [];
  for (const c of cards) {
    const sig = c.lines.map((l) => `${l.id}:${l.shares}`).join("|");
    const g = out.find((x) => x.sig === sig);
    if (g) g.names.push(c.name);
    else out.push({ sig, names: [c.name], lines: c.lines, spent: c.spent, left: c.left, fee: c.lines.reduce((s, l) => s + l.fee, 0) });
  }
  return out;
}
export const INVEST_NOTE = "股數照最近收盤估，實際以下單價格為準。網站不會幫你下單，這不是買進建議。";
