// 用講的記帳：Claude 或這裡的輸入框（SayBox.vue）只準備好一份，你看清楚、按「寫進去」才算（後端 voice.py；連接器沒有「確認」這個工具）。
// 看到的字和數字都是後端自己算的，不是 Claude 轉述的。網址帶 t：金額不留在手機的離線存檔裡（sw.js）。
import { reactive } from "vue";
import { api } from "./api.js";

const WAIT = 90 * 1000; // 後端在睡的時候要等它醒；再久就當沒連上，按鈕不要一直鎖著
export const getWaiting = () => api.getNow(`/voice/waiting?t=${Date.now()}`).then((r) => r.waiting);
export const writeIt = (id) => api.post("/voice/confirm", { id }, WAIT);
export const dropIt = (id) => api.post("/voice/drop", { id }, WAIT);
export const pickBank = (id, bank, again = []) => api.post("/voice/bank", { id, bank, again }, WAIT); // 錢從哪一家扣（進哪一家）：同一份重新試算

// 在網站上講的那一句（使用者 12/28）。放在這裡不放在元件裡：畫面重抓、換頁再回來，打到一半的字都還在。
// sent＝送出去的是哪一句；again＝看起來記過了，要不要再記；ok＝他說真的又有一筆的是哪幾項
// id、of＝準備好的是第幾份、是哪一句；lost＝回應斷了，不知道是第幾份
export const talk = reactive({ text: "", busy: false, error: "", again: "", n: 0, ok: [], sent: "", id: null, of: "", lost: false });
export const showNew = () => window.dispatchEvent(new Event("voice-ready")); // 上面那張卡馬上去拿，不等下一輪
export async function sayIt(text, ok = []) {
  text = text.trim();
  if (talk.busy || !text) return;
  Object.assign(talk, { busy: true, error: "", again: "", ok, sent: text });
  try {
    const r = await api.post("/voice/say", { text, again: ok }, WAIT);
    if (r.again) Object.assign(talk, { again: r.again, n: r.n });
    else { Object.assign(talk, { id: r.id, of: text, lost: false }); showNew(); }
  } catch (e) {
    talk.error = e.message;
    if (!(e.status >= 400 && e.status < 500)) { Object.assign(talk, { id: null, of: text, lost: true }); showNew(); } // 回應斷在半路：後端可能已經準備好了
  } finally { talk.busy = false; }
}
export const really = () => sayIt(talk.sent, [...talk.ok, talk.n]);
// 第 id 份寫好了：框裡還是那一句才清空。他已經在講下一句（或下一句沒聽懂、在問是不是又有一筆）的都不動
export function said(id) {
  if (id !== talk.id || talk.text.trim() !== talk.of) return;
  Object.assign(talk, { text: "", error: "", again: "", id: null, of: "" });
}

const LABEL = { shares: "股數", avg_cost: "均價", dividends: "累計現金股利", amount: "金額", left: "貸款餘額", rate: "利率 %", monthly: "月付金", end: "到期日", stop: "停損價", watch: "自選股" };
const say = (v) => (v == null ? "未填" : typeof v === "number" ? v.toLocaleString("zh-TW", { maximumFractionDigits: 4 }) : String(v));

// 一項 → 一行一個數字：{ label, from, to, same }。新的一家 from 是「沒有」，拿掉的 to 是「拿掉」
export function changeLines({ before, after, realized }) {
  const keys = Object.keys(LABEL).filter((k) => (k in (before ?? {}) || k in (after ?? {})) && !(k === "avg_cost" && after?.shares === 0)); // 全賣掉就沒有均價了
  const none = (k, v) => (k === "stop" && v == null ? "未設定" : say(v));
  const rows = keys.map((k) => {
    const from = before ? none(k, before[k]) : "無", to = after ? none(k, after[k]) : "刪除";
    return { label: LABEL[k], from, to, same: from === to };
  });
  if (realized?.pnl != null) rows.push({ label: "已實現損益", from: "", to: `${realized.pnl > 0 ? "+" : ""}${say(realized.pnl)}`, same: false });
  return rows;
}
