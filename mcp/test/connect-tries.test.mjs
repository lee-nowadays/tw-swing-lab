import { test } from "node:test";
import assert from "node:assert/strict";
import { BUSY, MAX_TRIES, WINDOW_MS, loginGuard, place } from "../src/guard.js";

test("打錯 8 次等 15 分鐘；打對了就重新算", () => {
  const g = loginGuard();
  for (let i = 0; i < MAX_TRIES; i++) assert.equal(g.take("203.0.113.1", i), true);
  assert.equal(g.take("203.0.113.1", 100), false);
  assert.equal(g.take("203.0.113.2", 100), true);
  assert.equal(g.take("203.0.113.1", WINDOW_MS + 50), true);
  const h = loginGuard();
  for (let i = 0; i < MAX_TRIES - 1; i++) h.take("203.0.113.1", 0);
  h.clear("203.0.113.1");
  assert.equal(h.take("203.0.113.1", 1), true);
  assert.equal(h.take("203.0.113.1", 1), true);
});

test("登入頁很忙時，沒試過的地方還是能試", () => {
  const g = loginGuard();
  for (let i = 0; i < BUSY; i++) assert.equal(g.take(`198.51.100.${i}`, 0), true);
  assert.equal(g.take("198.51.100.1", 1), false);
  assert.equal(g.take("203.0.113.1", 1), true);
  assert.equal(g.take("203.0.113.1", 1), false);
});

test("同一個網路換位址也算同一個地方", () => {
  assert.equal(place("2001:db8:1:2::5"), place("2001:0db8:0001:0002:1:2:3:4"));
  assert.notEqual(place("2001:db8:1:2::5"), place("2001:db8:1:3::5")); // 隔壁的網路不算同一個
  assert.notEqual(place("2001:db8:1::5"), place("2001:db8:2::5"));
  assert.equal(place("2001:db8::1"), "2001:db8:0:0");
  assert.equal(place("::ffff:203.0.113.1"), "203.0.113.1");
  assert.equal(place(null), "?");
});
