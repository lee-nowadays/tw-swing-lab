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
export const sellLimit = (id, close) => onTick(id, close * 0.98);

export function lotsText(n) {
  if (!(n > 0)) return "0 股";
  const lots = Math.floor(n / 1000), odd = n % 1000;
  return lots ? `${lots} 張${odd ? `＋零股 ${odd} 股` : ""}` : `零股 ${odd} 股`;
}

const fmt = (x) => Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 });

// 一筆台股買單要下的單，一行一張。day：哪一天（例如「12/18（五）」）；same：賣掉後同一天就買
export function buySteps({ id, shares, close, etf, day, same, stop }) {
  const lim = buyLimit(id, close);
  const lots = Math.floor(shares / 1000), odd = shares % 1000;
  const out = [];
  if (!etf) out.push(`${day} 9:00 開盤後先看：開盤價已經在停損價 ${fmt(stop)} 以下就不買，今天到這裡就好。`);
  const when = same ? "賣出成交後" : etf ? `${day} 8:30–9:00 ` : "9:00 後";
  if (lots) out.push(`整股 ${lots} 張：${when}掛「整股、現股、限價」${fmt(lim)}（收盤價加約 2%）。${etf ? "當天沒買到，隔天開盤改用市價買。" : "當天沒買到就算了，隔天再看網站。"}`);
  if (odd) out.push(`零股 ${odd} 股：${same ? "賣出成交後" : `${day} 9:00 後`}掛「盤中零股」限價 ${fmt(lim)}。${etf ? "當天沒買到，隔天 9:00 後再掛，限價填當時最低的賣價（委賣價）。" : "當天沒買到就算了。"}`);
  return out;
}

export function sellSteps({ id, shares, close, day }) {
  const lim = sellLimit(id, close);
  const lots = Math.floor(shares / 1000), odd = shares % 1000;
  const out = [];
  if (lots) out.push(`整股 ${lots} 張：${day} 8:30–9:00 掛「整股、現股、限價」${fmt(lim)}（收盤價減約 2%，確保賣掉，成交還是照當時的市價）。開盤後還沒賣掉，改用市價賣。`);
  if (odd) out.push(`零股 ${odd} 股：${day} 9:00 後掛「盤中零股」限價 ${fmt(lim)}。還沒賣掉，就把限價改成當時最高的買價（委買價）。`);
  return out;
}
