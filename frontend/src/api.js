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
    try { msg = (await resp.json()).detail || msg; } catch { /* 不是 JSON */ }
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

export const pct = (x, digits = 1) => (x == null ? "—" : `${x >= 0 ? "+" : ""}${(x * 100).toFixed(digits)}%`);
export const money = (x) => (x == null ? "—" : Math.round(x).toLocaleString("zh-TW"));
export const price = (x) => (x == null ? "—" : Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 }));
