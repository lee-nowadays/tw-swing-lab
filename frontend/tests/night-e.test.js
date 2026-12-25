// 12/25 審查後修的
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { N, S } from "../src/components/market/fmt.js";

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

test("負號全站同一種", () => {
  assert.equal(N(-1234.5), "−1,234.5");
  assert.equal(S(-0.5), "−0.5");
  assert.equal(S(0.5), "+0.5");
  const api = read("src/api.js");
  assert.equal(api.match(/replace\("-", "−"\)/g).length, 2); // pct、money
  assert.equal(read("src/views/PaperView.vue").match(/toFixed\(2\)\.replace\("-", "−"\)/g).length, 2);
});

test("service worker 不把網頁當成程式存起來；換新版後舊畫面點沒開過的頁會重新打開", () => {
  const sw = read("public/sw.js");
  assert.match(sw.slice(sw.indexOf("async function asset"), sw.indexOf("async function api")), /includes\("text\/html"\)/);
  assert.match(sw, /VERSION = "v4"/);
  assert.match(read("src/main.js"), /router\.onError/);
});

test("自選股存之前只認網站上現在的；離線改的設定連回來會補送", () => {
  assert.match(read("src/components/market/data.js"), /read\(api\.getNow\)/);
  const app = read("src/App.vue");
  assert.match(app, /retryOld\(\); resend\(\);/);
  assert.match(app, /settings\.unsaved\) saveNow\(\)/);
});

test("只改均價時股數用最新的，不蓋掉別台剛加買的", () => {
  const led = read("src/components/HoldingLedger.vue");
  const save = led.slice(led.indexOf("const saveMatch"), led.indexOf("// 加買、其他"));
  assert.match(save, /readNow\("\/holdings"\)/);
  assert.match(save, /m\.value\.shares === old\.shares \? now\.shares/);
  assert.match(save, /sameDay/);
});

test("部位分析：合併過的列代號欄叫 id，不能用 stock_id（會印成空的）", () => {
  const v = read("src/views/ExposureView.vue");
  assert.doesNotMatch(v.slice(0, v.indexOf("<script setup>")), /\btw\.(some|filter|map)\([^\n]*h\.stock_id/);
});
