// 「我賣了」：今天頁和持倉頁共用同一套，記賣出、記換股的錢、問要不要把賺賠算進本金。
import { api, getToday, money } from "./api.js";
import { netSale, settings } from "./settings.js";
import { todayTaipei } from "./when.js";

const ETFS = ["0050", "00631L"];

// 這檔是不是規則要換掉的核心 ETF：是的話回傳要換成哪一檔
export async function swapTargetFor(stockId) {
  if (!ETFS.includes(stockId)) return null;
  try {
    const t = (await getToday()).core?.target;
    return t && t !== stockId && ETFS.includes(t) ? t : null;
  } catch { return null; }
}

// 回傳 { ok, text }：text 是給人看的一句話
export async function recordSale({ holdingId, stockId, shares, price, soldOn }) {
  const swapTo = await swapTargetFor(stockId);
  const r = await api.post(`/holdings/${holdingId}/sell`, { shares: Number(shares), price: Number(price), sold_on: soldOn || todayTaipei() });
  if (swapTo) {
    // 換股的錢：舊的那檔可能分好幾天才賣完，錢一直加上去，直到換回來的那檔買足
    const got = netSale(stockId, Number(shares), Number(price));
    const prev = settings.core_swap && settings.core_swap.to === swapTo ? settings.core_swap : null;
    settings.core_swap = { to: swapTo, amount: Math.round((prev?.amount || 0) + got), day: prev?.day || todayTaipei() };
  }
  const us = r.market === "us";
  const key = us ? "capital_us" : "capital";
  const unit = us ? "US$" : "NT$";
  let text = r.pnl == null ? "記好了" : `記好了：${r.pnl >= 0 ? "賺" : "賠"} ${unit}${money(Math.abs(r.pnl))}${us ? "" : "（已扣手續費和證交稅）"}`;
  if (r.left) text += `。還剩 ${money(r.left)} 股，網站之後還會提醒你賣剩下的`;
  if (swapTo) text += `。賣得的錢記下來了，回「今天」會看到要買多少 ${swapTo}`;
  const cap = Number(settings[key]);
  if (r.pnl && cap > 0 && confirm(
    `這筆${r.pnl < 0 ? "賠" : "賺"}了 ${unit}${money(Math.abs(r.pnl))}。建議按「確定」，把${us ? "美股" : "台股"}本金改成 ${unit}${money(cap + r.pnl)}，之後每一份要買多少才會照你現在真的有的錢算。`)) {
    settings[key] = Math.round(cap + r.pnl);
  }
  return { ok: true, text };
}

// 記錯了刪掉賣出紀錄：股數會放回持倉；本金當時改過的話問要不要改回來
export async function undoSale(t) {
  const r = await api.del(`/trades/${t.id}`);
  const us = (r.market || t.market) === "us";
  const key = us ? "capital_us" : "capital";
  const cap = Number(settings[key]);
  const pnl = r.pnl ?? t.pnl;
  if (pnl && cap > 0 && confirm(`如果當時有把這筆賺賠算進本金，要把本金改回 ${us ? "US$" : "NT$"}${money(cap - pnl)} 嗎？沒改過就按「取消」。`)) {
    settings[key] = Math.round(cap - pnl);
  }
}
