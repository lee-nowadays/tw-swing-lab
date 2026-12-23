import { test } from "node:test";
import assert from "node:assert/strict";
import { noteFail, tooMany } from "../functions/_middleware.js";

test("猜密碼：15 分鐘內錯 8 次就先擋，過了 15 分鐘重算", () => {
  const m = new Map();
  for (let i = 0; i < 7; i++) noteFail("1.2.3.4", 1000 + i, m);
  assert.equal(tooMany("1.2.3.4", 2000, m), false);
  noteFail("1.2.3.4", 2000, m);
  assert.equal(tooMany("1.2.3.4", 2001, m), true);
  assert.equal(tooMany("5.6.7.8", 2001, m), false);
  assert.equal(tooMany("1.2.3.4", 1000 + 15 * 60 * 1000, m), false);
});

test("登入後回原本的頁面：只收站內路徑", async () => {
  const { safeNext } = await import("../functions/_middleware.js");
  assert.equal(safeNext("/holdings"), "/holdings");
  assert.equal(safeNext("/stock?q=2330"), "/stock?q=2330");
  assert.equal(safeNext("//evil.example"), "/");
  assert.equal(safeNext("https://evil.example"), "/");
  assert.equal(safeNext("/login"), "/");
  assert.equal(safeNext(null), "/");
});
