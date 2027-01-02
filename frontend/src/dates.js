// 日期的寫法：今年只寫「12/22」，其他年寫「2025/6/1」（以前的「26/12/22」容易看成 2022 年）
export function shortDay(s, thisYear = new Date().getFullYear()) {
  if (!s) return "—";
  const [y, m, d] = String(s).slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return String(s);
  return y === thisYear ? `${m}/${d}` : `${y}/${m}/${d}`;
}
// 放不下年份的小地方（格子、標籤）：離今天半年內的只寫「12/31」，跨年也不會看錯；更早的照樣寫年份
export function nearDay(s, now = Date.now()) {
  const t = Date.parse(String(s ?? "").slice(0, 10));
  return Math.abs(now - t) < 183 * 864e5 ? shortDay(s, new Date(t).getUTCFullYear()) : shortDay(s);
}
// 日期選擇器：不能選今天（台灣時間）以後的日子
export function ymdLocal(ts) {
  const d = new Date(ts);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// 日期欄打字（使用者 12/24：日期卡手）：20251224、2025/12/24、2025-12-24、114/12/24、1141224、251224、12/24、1224 都認得。
// 沒寫年份＝最近一個過去的那天。看不懂或在今天之後回 ""，空白回 null。
export function parseDay(text, today) {
  const s = String(text ?? "").normalize("NFKC").trim().replace(/[年月.\-\s]+/g, "/").replace(/日$/, "").replace(/^\/+|\/+$/g, "");
  if (!s) return null;
  let y, m, d;
  if (/^\d+$/.test(s)) {
    if (![4, 6, 7, 8].includes(s.length)) return "";
    d = s.slice(-2); m = s.slice(-4, -2); y = s.slice(0, -4);
  } else {
    const p = s.split("/");
    if (p.length < 2 || p.length > 3 || !p.every((x) => /^\d+$/.test(x))) return "";
    [y, m, d] = p.length === 3 ? p : ["", ...p];
  }
  if (m.length > 2 || d.length > 2 || y.length > 4 || y.length === 1) return "";
  const pad = (n) => String(Number(n)).padStart(2, "0");
  const iso = (yy) => `${yy}-${pad(m)}-${pad(d)}`;
  let out;
  if (!y) {
    const ty = Number(today.slice(0, 4));
    out = iso(iso(ty) > today ? ty - 1 : ty);
  } else {
    const n = Number(y);
    out = iso(y.length === 4 ? n : y.length === 3 ? n + 1911 : 2000 + n);
  }
  const t = new Date(`${out}T00:00:00Z`);
  if (Number.isNaN(t.getTime()) || t.toISOString().slice(0, 10) !== out || out < "1950" || out > today) return "";
  return out;
}
