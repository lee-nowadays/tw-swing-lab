// 手機推播（使用者 12/23）：台股大盤強弱、ETF 換檔規則、QQQ 規則有變的那天推一則通知。
// iPhone 要 iOS 16.4 以上，而且要先「加入主畫面」、從主畫面的圖示打開才能開通知。
import { reactive } from "vue";
import { api } from "./api.js";

// 今天頁上下兩張開關共用同一個狀態（審查 12/23）。sure＝網站也記著這台（只有手機這邊有訂閱的話收不到）
export const pushState = reactive({ on: false, checked: false, sure: false });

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
  if (ios && !standalone) return { ok: false, why: "iPhone 請先用 Safari 開啟本站，點「分享」→「加入主畫面」，再從主畫面開啟，才能使用推播通知。" };
  if (!("serviceWorker" in nav) || !("PushManager" in env) || !("Notification" in env)) {
    return { ok: false, why: "這個瀏覽器不支援推播通知。" };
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

function tell(sub) {
  const label = /iPhone|iPad|Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1 ? "iPhone／iPad" : /Android/.test(navigator.userAgent) ? "Android" : "電腦";
  return api.post("/push/subscribe", { subscription: sub.toJSON(), label });
}

// 打開網站時：這台有訂閱就再跟網站說一次。上次沒記到、瀏覽器自己換過訂閱的，這樣就會補上（同一台只會有一筆）。
let syncing = null; // 上下兩張卡同時掛上來，只說一次
export function sync() {
  syncing ??= (async () => {
    const sub = await current();
    if (!sub) return;
    pushState.on = true; // 後端可能還在睡，先照手機這邊的顯示
    try { await tell(sub); pushState.sure = true; }
    catch (e) { if (e.status === 400 || e.status === 422) pushState.on = false; } // 網站不收才算沒開；連不上的不知道
  })().finally(() => { syncing = null; });
  return syncing;
}

export async function enable() {
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("沒有通知權限，請到手機或瀏覽器的「設定」允許通知");
  const { public_key: key } = await api.get("/push");
  const reg = await registration();
  let sub = await reg.pushManager.getSubscription();
  if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
  // 網站沒記到就把手機這邊的也取消，不然下次打開會以為開好了，卻永遠收不到
  try { await tell(sub); } catch (e) { await sub.unsubscribe().catch(() => {}); throw e; }
  pushState.sure = true;
  await api.post("/push/test", { endpoint: sub.endpoint });
  return sub;
}

export async function disable() {
  const sub = await current();
  if (!sub) return;
  await api.post("/push/unsubscribe", { endpoint: sub.endpoint }).catch(() => {});
  await sub.unsubscribe();
}
