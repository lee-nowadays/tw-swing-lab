// 「我賣了」：今天頁和持倉頁共用同一套：記賣出、記換檔賣得的錢、把賺賠算進本金、刪掉記錯的。
import { api, money } from "./api.js";
import { settings } from "./settings.js";
import { todayTaipei } from "./when.js";

// 換檔、1 月調回賣了多少，「今天」頁直接看賣出紀錄算，這裡不用另外記
// 回傳 { text, pnl, market, left }
export async function recordSale({ holdingId, stockId, shares, price, soldOn }) {
  const r = await api.post(`/holdings/${holdingId}/sell`, { shares: Number(shares), price: Number(price), sold_on: soldOn || todayTaipei() });
  const us = r.market === "us";
  const unit = us ? "US$" : "NT$";
  let text = r.pnl == null ? "記好了" : `記好了：這筆${r.pnl >= 0 ? "賺" : "賠"} ${unit}${money(Math.abs(r.pnl))}${us ? "" : "（已扣手續費和證交稅）"}`;
  if (r.left) text += `。這一筆還剩 ${money(r.left)} 股`;
  if (!us && settings.core_swap?.from === stockId) text += `。換檔賣的錢記下來了，「今天」頁會告訴你買多少 ${settings.core_swap.to}`;
  return { text, pnl: r.pnl, market: us ? "us" : "tw", left: r.left };
}

// 賺賠算進本金（使用者按「算進去」才改）
export function addPnl(market, pnl) {
  const key = market === "us" ? "capital_us" : "capital";
  const cap = Number(settings[key]);
  if (cap > 0 && pnl) settings[key] = Math.round(cap + pnl);
}

// 刪掉記錯的賣出紀錄：新版網站會把股數放回持倉（換檔賣了多少是看賣出紀錄算的，會跟著變）
export async function undoSale(t) {
  const r = await api.del(`/trades/${t.id}`);
  const restored = "pnl" in r; // 舊版網站只回 {ok}，不會放回持倉
  const text = restored ? `刪好了，${money(t.shares)} 股放回持倉。` : `刪好了。持倉沒有自動加回去，要的話自己在上面「＋ 加入」補回 ${money(t.shares)} 股。`;
  return { text, pnl: t.pnl, market: t.market === "us" ? "us" : "tw" };
}
