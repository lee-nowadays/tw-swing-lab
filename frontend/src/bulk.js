// 一次貼上全部持倉：每行「代號 股數 成本」（空白、Tab 或逗號隔開都可以）。
// 股數可以寫「2張」「1張350股」或直接 1350；成本可空白。回傳每一行的結果，壞的行寫原因，不會存。
const ID = /^(?:\d{4,6}[A-Z]?|[A-Z][A-Z.\-]{0,9})$/;

export function parseShares(s) {
  const t = String(s || "").replace(/,/g, "").trim();
  const m = t.match(/^(?:(\d+)\s*張)?\s*(?:(\d+)\s*股?)?$/);
  if (!m || (!m[1] && !m[2])) return null;
  const n = Number(m[1] || 0) * 1000 + Number(m[2] || 0);
  return n > 0 ? n : null;
}

function splitLine(line) {
  const t = line.trim();
  if (/[\t ]/.test(t)) return t.split(/[\t ]+/);
  return t.split(/[,，、]/).map((x) => x.trim());
}

export function parseBulk(text) {
  const rows = [];
  for (const raw of String(text || "").split(/\r?\n/)) {
    if (!raw.trim() || raw.trim().startsWith("#")) continue;
    const parts = splitLine(raw).filter(Boolean);
    // 「1張 350股」這種被空白拆開的股數合回來
    while (parts.length > 3 && /張$/.test(parts[1])) parts.splice(1, 2, parts[1] + parts[2]);
    const [idRaw, sharesRaw, costRaw] = parts;
    const stock_id = String(idRaw || "").toUpperCase();
    const shares = parseShares(sharesRaw);
    const cost = costRaw == null || costRaw === "" ? null : Number(String(costRaw).replace(/,/g, ""));
    let error = "";
    if (!ID.test(stock_id)) error = "看不懂股票代號";
    else if (!shares) error = "股數要大於 0（可寫 1350、2張 或 1張350股）";
    else if (cost != null && !(cost >= 0)) error = "成本要是數字";
    rows.push({ line: raw.trim(), stock_id, shares, cost, error });
  }
  return rows;
}
