// 手機推播（使用者 12/23）：台股大盤強弱、ETF 換檔規則、QQQ 規則有變的那天推一則通知。
// iPhone 要 iOS 16.4 以上，而且要先「加入主畫面」、從主畫面的圖示打開才能開通知。
import { reactive } from "vue";
import { api } from "./api.js";

// 今天頁上下兩張開關共用同一個狀態（審查 12/23）
export const pushState = reactive({ on: false, checked: false });

export function keyBytes(b64) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

// 這台裝置能不能開通知；不能的話給一句原因
export function support(env = globalThis) {
  const nav = env.navigator || {};
  const ua = nav.userAgent || "";
  // iPadOS 的瀏覽器自稱 Macintosh，用觸控點數分辨
  const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && (nav.maxTouchPoints || 0) > 1);
  const standalone = nav.standalone === true || !!env.matchMedia?.("(display-mode: standalone)")?.matches;
  if (ios && !standalone) return { ok: false, why: "iPhone 要先在 Safari 按分享 →「加入主畫面」，從主畫面的圖示打開，才能開通知。" };
  if (!("serviceWorker" in nav) || !("PushManager" in env) || !("Notification" in env)) {
    return { ok: false, why: "這個瀏覽器不支援通知。" };
  }
  return { ok: true, why: "" };
}

async function registration() {
  return navigator.serviceWorker.ready;
}

export async function current() {
  const reg = await registration();
  return reg.pushManager.getSubscription();
}

export async function enable() {
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("通知沒有被允許，可以到手機的設定裡打開");
  const { public_key: key } = await api.get("/push");
  const reg = await registration();
  let sub = await reg.pushManager.getSubscription();
  if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
  const label = /iPhone|iPad|Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1 ? "iPhone／iPad" : /Android/.test(navigator.userAgent) ? "Android" : "電腦";
  await api.post("/push/subscribe", { subscription: sub.toJSON(), label });
  await api.post("/push/test", { endpoint: sub.endpoint });
  return sub;
}

export async function disable() {
  const sub = await current();
  if (!sub) return;
  await api.post("/push/unsubscribe", { endpoint: sub.endpoint }).catch(() => {});
  await sub.unsubscribe();
}
