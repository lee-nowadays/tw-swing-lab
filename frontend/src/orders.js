// 下單用的小工具：台股升降單位、張和零股分開下、每一張單怎麼掛。
// 規則（證交所）：整股 8:30–9:00 可以先掛，開盤後可以用市價；零股 9:00–13:30「盤中零股」，只能限價。

// 升降單位：ETF 50 元以下 0.01、50 元以上 0.05；股票 10／50／100／500／1000 元分段
export function tick(id, px) {
  if (String(id).startsWith("00")) return px < 50 ? 0.01 : 0.05;
  if (px < 10) return 0.01;
  if (px < 50) return 0.05;
  if (px < 100) return 0.1;
  if (px < 500) return 0.5;
  if (px < 1000) return 1;
  return 5;
}
// 對齊升降單位（往下取，買的不會多花、賣的更容易成交）
export function onTick(id, px) {
  if (!(px > 0)) return null;
  const t = tick(id, px);
  return Number((Math.floor(px / t + 1e-9) * t).toFixed(2));
}
export const buyLimit = (id, close) => onTick(id, close * 1.02);
// 個股：開盤比訊號日收盤高超過 4% 就不買（和模擬帳戶、回測同一條），所以限價就填收盤價加 4%
export const MAX_GAP_UP = 0.04;
export const stockLimit = (id, close) => onTick(id, close * (1 + MAX_GAP_UP));
export const sellLimit = (id, close) => onTick(id, close * 0.98);

export function lotsText(n) {
  if (!(n > 0)) return "0 股";
  const lots = Math.floor(n / 1000), odd = n % 1000;
  return lots ? `${lots} 張${odd ? `＋零股 ${odd} 股` : ""}` : `零股 ${odd} 股`;
}

const fmt = (x) => Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 });

// 一筆台股買單要下的單，一行一張。day：哪一天（例如「12/18（五）」）
// same：要等今天賣出成交後才買（換檔、1 月調回），當天 13:30 收盤前買
// fixed：價格和股數已經定好不會重算（1 月調回）
export function buySteps({ id, shares, close, etf, day, same, stop, fixed }) {
  const lim = fmt(etf ? buyLimit(id, close) : stockLimit(id, close));
  const lots = Math.floor(shares / 1000), odd = shares % 1000;
  const again = fixed ? "當天沒買到，隔天照這張卡片同樣的數量和價格再下一次。" : "當天沒買到，隔天照網站新的卡片再下單（會用新的收盤價重算）。";
  const out = [];
  if (!etf) out.push(`${day} 9:00 開盤後先看：開盤價高於 ${lim}（收盤價加 4%；除權息那天改用參考價加 4%），或已經在停損價 ${fmt(stop)} 以下，就不買，今天到這裡就好。模擬帳戶也是照這條規則。`);
  if (lots) {
    const when = same ? "賣出成交後（當天 13:30 收盤前）" : etf ? `${day} 8:30–9:00 ` : "9:00 後";
    out.push(`整股：${when}下單，選「整股、現股、限價、ROD」，數量填 ${lots}（單位是張），價格填 ${lim}（收盤價加${etf ? "約 2%" : " 4%"}）。${etf ? again : "當天沒買到就算了，隔天再看網站。"}`);
  }
  if (odd) {
    const when = same ? "賣出成交後（當天 13:30 前）" : `${day} 9:00 後`;
    out.push(`零股：${when}下單，選「盤中零股、現股、限價」，數量填 ${odd}（單位是股），價格填 ${lim}。${etf ? again : "當天沒買到就算了。"}`);
  }
  return out;
}

export function sellSteps({ id, shares, close, day }) {
  const lim = fmt(sellLimit(id, close));
  const lots = Math.floor(shares / 1000), odd = shares % 1000;
  const out = [];
  if (lots) out.push(`整股：${day} 8:30–9:00 下單，選「整股、現股、限價、ROD」，數量填 ${lots}（單位是張），價格填 ${lim}（收盤價減約 2%）。掛低一點只是確保一開盤就賣掉，實際多半照開盤價成交，不會真的用這麼低的價錢賣。9:05 還沒成交，就在券商 App 的「委託查詢」刪掉這張單，改下一張「市價」單。`);
  if (odd) out.push(`零股：${day} 9:00 後下單，選「盤中零股、現股、限價」，數量填 ${odd}（單位是股），價格填 ${lim}。9:10 還沒成交，就刪單重下，價格填當時最高的買價（委買價）。`);
  return out;
}
