// 用講的記帳：Claude 或這裡的輸入框（SayBox.vue）只準備好一份，你看清楚、按「寫進去」才算（後端 voice.py；連接器沒有「確認」這個工具）。
// 看到的字和數字都是後端自己算的，不是 Claude 轉述的。網址帶 t：金額不留在手機的離線存檔裡（sw.js）。
import { reactive } from "vue";
import { api } from "./api.js";

export const getWaiting = () => api.getNow(`/voice/waiting?t=${Date.now()}`).then((r) => r.waiting);
export const writeIt = (id) => api.post("/voice/confirm", { id });
export const dropIt = (id) => api.post("/voice/drop", { id });

// 在網站上講的那一句（使用者 12/28）。放在這裡不放在元件裡：畫面重抓、換頁再回來，打到一半的字都還在。
// id＝講出來的那一份；banks、way＝買賣的錢可以從哪幾家扣（進）；again＝看起來記過了，要不要再記
export const talk = reactive({ text: "", busy: false, error: "", again: "", id: null, banks: [], way: "", sent: null });
const clear = () => Object.assign(talk, { error: "", again: "", id: null, banks: [], way: "" });
// more：{ again } 真的又有一筆；{ bank, ccy } 他按的那一家。這兩種接著上次送出去的那一句，不看後來又改的字
export async function sayIt(text, more = null) {
  const body = more && talk.sent ? { ...talk.sent, ...more } : { text: text.trim(), ...more };
  if (talk.busy || !body.text) return;
  clear();
  talk.busy = true;
  try {
    const r = await api.post("/voice/say", body);
    talk.sent = body;
    if (r.again) talk.again = r.again;
    else {
      Object.assign(talk, { id: r.id, banks: r.banks || [], way: r.way || "" });
      window.dispatchEvent(new Event("voice-ready")); // 上面那張卡馬上去拿，不等下一輪
    }
  } catch (e) { talk.error = e.message; } finally { talk.busy = false; }
}
// 寫好了：清空，準備講下一句。按「不要」的留著，改一兩個字再送就好
export function said(id, yes) {
  if (talk.id !== id) return;
  clear();
  talk.sent = null;
  if (yes) talk.text = "";
}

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
