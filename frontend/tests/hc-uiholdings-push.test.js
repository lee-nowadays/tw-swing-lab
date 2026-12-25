// 手機通知：網站沒記到就不能說「已開啟」
import { test } from "node:test";
import assert from "node:assert/strict";
import * as P from "../src/push.js";

globalThis.window = { location: { reload() {} }, dispatchEvent() {} };
let sub = null, posts = [], answer = () => ({ ok: true });
const make = () => ({ endpoint: "https://push.invalid/e1", toJSON() { return { endpoint: this.endpoint, keys: {} }; }, unsubscribe: async () => { sub = null; return true; } });
const reg = { pushManager: { getSubscription: async () => sub, subscribe: async () => (sub = make()) } };
Object.defineProperty(globalThis, "navigator", { configurable: true, value: { userAgent: "Android", serviceWorker: { ready: Promise.resolve(reg) } } });
globalThis.Notification = { requestPermission: async () => "granted" };
globalThis.fetch = async (url, { method = "GET" } = {}) => {
  if (method === "GET") return Response.json({ public_key: "BAEC_w" });
  posts.push(url.replace("/api", ""));
  const r = answer(url);
  if (r instanceof Error) throw r;
  return r.status ? Response.json({ detail: "不行" }, { status: r.status }) : Response.json(r);
};
const start = (s, a = () => ({ ok: true })) => { sub = s; posts = []; answer = a; Object.assign(P.pushState, { on: false, checked: false, sure: false }); };

test("開通知時網站沒記到：手機這邊也取消，不會留一個收不到的", async () => {
  start(null, () => ({ status: 502 }));
  await assert.rejects(P.enable());
  assert.equal(sub, null);
  // 記到了、只是試傳那則沒到：不取消
  start(null, (u) => (u.endsWith("/test") ? { status: 502 } : { ok: true }));
  await assert.rejects(P.enable());
  assert.ok(sub);
});

test("打開網站時，這台有訂閱就再跟網站說一次（只說一次）；沒有就不送", async () => {
  start(make());
  await Promise.all([P.sync(), P.sync()]); // 上下兩張卡同時掛上來
  assert.deepEqual(posts, ["/push/subscribe"]);
  assert.deepEqual([P.pushState.on, P.pushState.sure], [true, true]);
  start(null);
  await P.sync();
  assert.deepEqual([posts, P.pushState.on], [[], false]);
});

test("連不上：照樣當開著，但不說確認過；網站不收：當沒開", async () => {
  start(make(), () => new TypeError("Failed to fetch"));
  await P.sync();
  assert.deepEqual([P.pushState.on, P.pushState.sure], [true, false]);
  start(make(), () => ({ status: 400 }));
  await P.sync();
  assert.equal(P.pushState.on, false);
});
