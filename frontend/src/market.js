// 現在看台股還是美股：整個網站共用一個開關，記在這台裝置。
// 市場、選股、個股三頁台股美股各有自己的網址（/ 和 /us…），打開哪一個就是看哪一邊；「我的」底下的頁面網址一樣，照開關顯示。
import { reactive } from "vue";
import { isUs } from "./holdings.js";

const KEY = "market";
const saved = () => { try { return localStorage.getItem(KEY) === "us" ? "us" : "tw"; } catch { return "tw"; } };
export const market = reactive({ cur: saved(), get us() { return this.cur === "us"; } });
export function setMarket(m) {
  market.cur = m === "us" ? "us" : "tw";
  try { localStorage.setItem(KEY, market.cur); } catch { /* 存不下就只記到關掉網站 */ }
}

export const MARKETS = [["tw", "台股"], ["us", "美股"]];
export const moneyNote = (m) => (m === "us" ? "金額是美元 US$" : "金額是新台幣 NT$");
export const marketOf = (h) => (h?.market === "us" || isUs(h?.stock_id) ? "us" : "tw");
export const only = (list, m) => (list || []).filter((h) => marketOf(h) === m);

// 這個網址是哪一邊的；「我的」底下的頁面兩邊共用，回 null
export function marketOfPath(path) {
  if (/^\/us(\/|$)/.test(path)) return "us";
  return path === "/" || /^\/(screen|stock)(\/|$)/.test(path) ? "tw" : null;
}
// 下面那排導覽要去哪裡
export const homeOf = (m) => (m === "us" ? "/us" : "/");
export const screenOf = (m) => (m === "us" ? "/us/screen" : "/screen");
export const stockOf = (m) => (m === "us" ? "/us/stock" : "/stock");
export const stockLink = (id) => `${stockOf(isUs(id) ? "us" : "tw")}/${id}`;
// 按開關之後去哪一頁：停在同一種頁面；正在看某一檔時，另一邊沒有那一檔，回到個股頁的開頭
export function pathFor(path, m) {
  const kind = path.replace(/^\/us(?=\/|$)/, "") || "/";
  if (kind.startsWith("/stock")) return stockOf(m);
  if (kind.startsWith("/screen")) return screenOf(m);
  return kind === "/" ? homeOf(m) : null; // null：網址不用變
}
