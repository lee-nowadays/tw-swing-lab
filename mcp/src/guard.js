// 登入頁的次數限制；已經連上的不受影響。
export const WINDOW_MS = 15 * 60 * 1000;
export const MAX_TRIES = 8;
export const BUSY = 60;

// 同一個網路算同一個地方：IPv6 看前四段（/64），IPv4 看整個
export function place(ip) {
  const s = String(ip || "?");
  if (s.includes(".") || !s.includes(":")) return s.split(":").at(-1);
  const head = s.split("::")[0].split(":").filter(Boolean);
  return [0, 1, 2, 3].map((i) => (head[i] || "0").toLowerCase().replace(/^0+(?=.)/, "")).join(":");
}

export function loginGuard() {
  let tries = [];
  return {
    // 每送出一次算一次；回傳這次能不能試
    take(ip, now = Date.now()) {
      const who = place(ip);
      tries = tries.filter((t) => now - t.at < WINDOW_MS);
      const limit = tries.length >= BUSY ? 1 : MAX_TRIES;
      if (tries.filter((t) => t.who === who).length >= limit) return false;
      tries.push({ who, at: now });
      return true;
    },
    // 打對了：這個地方重新算
    clear(ip) { tries = tries.filter((t) => t.who !== place(ip)); },
  };
}
