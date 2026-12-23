import test from "node:test";
import assert from "node:assert/strict";
import { keyBytes, support } from "../src/push.js";

test("推播公鑰 base64url 轉成位元組", () => {
  const b = keyBytes("BAEC_w");
  assert.deepEqual([...b], [4, 1, 2, 255]);
});

test("iPhone 沒加到主畫面時說明要怎麼做；支援時可以開", () => {
  const ios = { navigator: { userAgent: "iPhone", serviceWorker: {} }, matchMedia: () => ({ matches: false }) };
  assert.equal(support(ios).ok, false);
  assert.match(support(ios).why, /加入主畫面/);
  const ok = { navigator: { userAgent: "iPhone", standalone: true, serviceWorker: {} }, PushManager: {}, Notification: {} };
  assert.equal(support(ok).ok, true);
  assert.equal(support({ navigator: { userAgent: "Firefox" } }).ok, false);
});

test("iPad（自稱 Macintosh、有觸控）也要先加入主畫面", () => {
  const ipad = { navigator: { userAgent: "Macintosh", maxTouchPoints: 5, serviceWorker: {} }, PushManager: {}, Notification: {},
    matchMedia: () => ({ matches: false }) };
  assert.match(support(ipad).why, /加入主畫面/);
});
