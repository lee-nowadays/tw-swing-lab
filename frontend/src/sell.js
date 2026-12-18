// 「我賣了」：今天頁和持倉頁共用同一套：記賣出、記換檔賣得的錢、把賺賠算進本金、刪掉記錯的。
import { api, money } from "./api.js";
import { loadSettings, netSale, settings } from "./settings.js";
import { todayTaipei } from "./when.js";

// swap：這筆是照「今天」頁的換檔提醒賣的（賣得的錢拿去買另一檔 ETF）
// 回傳 { text, pnl, market, left }
export async function recordSale({ holdingId, stockId, shares, price, soldOn, swap = false }) {
  await loadSettings(true); // 另一台裝置可能剛改過換檔紀錄或本金，先讀最新的
  const r = await api.post(`/holdings/${holdingId}/sell`, { shares: Number(shares), price: Number(price), sold_on: soldOn || todayTaipei() });
  const sw = settings.core_swap;
  if (swap && sw && sw.from === stockId) {
    settings.core_swap = { ...sw, sold: (sw.sold || 0) + Number(shares), amount: Math.round((sw.amount || 0) + netSale(stockId, Number(shares), Number(price))) };
  }
  const us = r.market === "us";
  const unit = us ? "US$" : "NT$";
  let text = r.pnl == null ? "記好了" : `記好了：這筆${r.pnl >= 0 ? "賺" : "賠"} ${unit}${money(Math.abs(r.pnl))}${us ? "" : "（已扣手續費和證交稅）"}`;
  if (r.left) text += `。這一筆還剩 ${money(r.left)} 股`;
  if (swap && sw) text += `。賣得的錢記下來了，「今天」頁會告訴你買多少 ${sw.to}`;
  return { text, pnl: r.pnl, market: us ? "us" : "tw", left: r.left };
}

// 賺賠算進本金（使用者按「算進去」才改）
export function addPnl(market, pnl) {
  const key = market === "us" ? "capital_us" : "capital";
  const cap = Number(settings[key]);
  if (cap > 0 && pnl) settings[key] = Math.round(cap + pnl);
}

// 刪掉記錯的賣出紀錄：新版網站會把股數放回持倉；換檔賣得的錢也扣回來
export async function undoSale(t) {
  await loadSettings(true);
  const r = await api.del(`/trades/${t.id}`);
  const sw = settings.core_swap;
  if (sw && sw.from === t.stock_id && (t.sold_on || "") >= (sw.day || "")) {
    settings.core_swap = { ...sw, sold: Math.max(0, (sw.sold || 0) - t.shares),
      amount: Math.max(0, Math.round((sw.amount || 0) - netSale(t.stock_id, t.shares, t.price))) };
  }
  const restored = "pnl" in r; // 舊版網站只回 {ok}，不會放回持倉
  const text = restored ? `刪好了，${money(t.shares)} 股放回持倉。` : `刪好了。持倉沒有自動加回去，要的話自己在上面「＋ 加入」補回 ${money(t.shares)} 股。`;
  return { text, pnl: t.pnl, market: t.market === "us" ? "us" : "tw" };
}
