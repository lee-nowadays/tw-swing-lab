// 打的字 → 哪一檔股票。持倉、個股頁、策略回測共用。
import { api } from "./api.js";

const norm = (s) => String(s ?? "").normalize("NFKC").trim().toUpperCase();

// 代號或名稱完全一樣就回那一檔（{ stock_id, name, close, close_date }），找不到回 null；連不上會丟錯。
// 全形、大小寫沒關係。只像一半的不猜：「元大高」可能是好幾檔。
// market："tw"／"us" 只找那一邊，不給就兩邊都找
export async function resolveStock(text, market = "") {
  const q = norm(text);
  if (!q) return null;
  const list = await api.get(`/stocks?q=${encodeURIComponent(q)}${market ? `&market=${market}` : ""}`);
  const same = list.filter((s) => norm(s.name) === q);
  // 同名的有好幾檔時（神達 2315 已下市、3706 現在的），先挑有收盤價的
  return list.find((s) => norm(s.stock_id) === q) || same.find((s) => s.close != null) || same[0] || null;
}

// 清單裡還符合現在這幾個字的（和後端 search_stocks 同一個規則：代號開頭、或名稱裡有）。
// 新的清單回來之前先這樣篩，不然打完整的代號馬上按 Enter，會選到上一批的第一檔
export function keepMatching(items, text) {
  const q = norm(text);
  return items.filter((s) => norm(s.stock_id).startsWith(q) || norm(s.name).includes(q));
}

// 資料庫沒有、但寫法像代號的（剛上市的 ETF、還沒追蹤的美股）：回整理好的代號，不像就回 ""。
// 台股 4～6 個數字，後面可以有一個英文字母；美股 1～5 個英文字母，可以有 .B、-B
export function codeLike(text) {
  const q = norm(text);
  return /^(\d{4,6}[A-Z]?|[A-Z]{1,5}([.-][A-Z]{1,2})?)$/.test(q) ? q.replace(".", "-") : ""; // 美股行情那邊寫 BRK-B
}
