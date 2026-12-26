// 用講的記帳：Claude 只能準備好一份，你在這裡看清楚、按「寫進去」才算（後端 voice.py；連接器沒有「確認」這個工具）。
// 看到的字和數字都是後端自己算的，不是 Claude 轉述的。網址帶 t：金額不留在手機的離線存檔裡（sw.js）。
import { api } from "./api.js";

export const getWaiting = () => api.getNow(`/voice/waiting?t=${Date.now()}`).then((r) => r.waiting);
export const writeIt = (id) => api.post("/voice/confirm", { id });
export const dropIt = (id) => api.post("/voice/drop", { id });

const LABEL = { shares: "股數", avg_cost: "均價", dividends: "累計配息", amount: "金額", left: "還剩本金", rate: "年利率 %", monthly: "每月還", end: "還到", stop: "停損價", watch: "在這一組" };
const say = (v) => (v == null ? "沒填" : typeof v === "number" ? v.toLocaleString("zh-TW", { maximumFractionDigits: 4 }) : String(v));

// 一項 → 一行一個數字：{ label, from, to, same }。新的一家 from 是「沒有」，拿掉的 to 是「拿掉」
export function changeLines({ before, after, realized }) {
  const keys = Object.keys(LABEL).filter((k) => (k in (before ?? {}) || k in (after ?? {})) && !(k === "avg_cost" && after?.shares === 0)); // 全賣掉就沒有均價了
  const none = (k, v) => (k === "stop" && v == null ? "沒設" : say(v));
  const rows = keys.map((k) => {
    const from = before ? none(k, before[k]) : "沒有", to = after ? none(k, after[k]) : "拿掉";
    return { label: LABEL[k], from, to, same: from === to };
  });
  if (realized?.pnl != null) rows.push({ label: "這筆賺賠", from: "", to: `${realized.pnl > 0 ? "+" : ""}${say(realized.pnl)}`, same: false });
  return rows;
}
