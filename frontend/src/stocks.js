// 打的字 → 哪一檔（代號或名稱完全一樣，或清單只有一檔）；找不到回 null。這是最小版，合併時以 a 的為準
import { api } from "./api.js";
export async function resolveStock(text) {
  const t = String(text || "").normalize("NFKC").trim();
  if (!t) return null;
  const list = await api.get(`/stocks?q=${encodeURIComponent(t)}`);
  const hit = list.find((s) => s.stock_id.toUpperCase() === t.toUpperCase() || s.name === t) || (list.length === 1 ? list[0] : null);
  return hit ? { stock_id: hit.stock_id, name: hit.name } : null;
}
