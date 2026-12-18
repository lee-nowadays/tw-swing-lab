// 後端在 Render 免費方案，閒置 15 分鐘會睡著，第一次打開要等它醒來（約 30～60 秒）
async function request(method, path, body) {
  const resp = await fetch(`/api${path}`, {
    method,
    headers: body ? { "content-type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (resp.status === 401 && (resp.headers.get("content-type") || "").includes("json")) {
    const detail = await resp.clone().json().catch(() => ({}));
    if (detail.detail === "需要登入") window.location.reload(); // 登入過期，回到密碼頁
  }
  if (!resp.ok) {
    let msg = `${resp.status}`;
    try {
      const d = (await resp.json()).detail;
      // 422 時 detail 是一串欄位錯誤，挑出看得懂的那句
      msg = Array.isArray(d) ? d.map((x) => `${(x.loc || []).at(-1) ?? ""} ${x.msg ?? ""}`.trim()).join("；") : d || msg;
    } catch { /* 不是 JSON */ }
    throw new Error(msg);
  }
  return resp.json();
}

export const api = {
  get: (p) => request("GET", p),
  post: (p, b) => request("POST", p, b),
  put: (p, b) => request("PUT", p, b),
  del: (p) => request("DELETE", p),
};

// /today 一次載入給分頁列和今天頁共用；出錯就丟掉快取，下次重抓
let todayPromise = null;
export function getToday(fresh = false) {
  if (fresh || !todayPromise) todayPromise = api.get("/today").catch((e) => { todayPromise = null; throw e; });
  return todayPromise;
}

export const pct = (x, digits = 1) => {
  if (x == null) return "—";
  const s = (x * 100).toFixed(digits);
  return Number(s) === 0 ? `${(0).toFixed(digits)}%` : `${x > 0 ? "+" : ""}${s}%`;
};
// 漲跌顏色：0 不上色
export const sign = (x, digits = 1) => (x == null || Number((x * 100).toFixed(digits)) === 0 ? "zero" : x > 0 ? "pos" : "neg");
export const money = (x) => (x == null ? "—" : Math.round(x).toLocaleString("zh-TW"));
export const price = (x) => (x == null ? "—" : Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 }));
