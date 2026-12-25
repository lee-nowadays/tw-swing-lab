// 賺賠算進本金：另一台可能改過本金
import { test } from "node:test";
import assert from "node:assert/strict";
import { reset, srv, wrote } from "./hc-uiholdings-site.js";

const sell = await import("../src/sell.js"); // 會讀 localStorage，要等假的網站先備好
const { loadSettings, settings } = await import("../src/settings.js");

test("賺賠算進本金：加在網站上最新的本金；讀不到就不改", async () => {
  reset();
  await loadSettings();
  assert.equal(settings.capital, 800000);
  srv.settings.capital = 1200000; // 別台改的
  assert.equal(await sell.addPnl("tw", 100.4), true);
  assert.deepEqual([srv.settings.capital, settings.capital], [1200100, 1200100]);
  reset({ fail: /settings/ });
  srv.settings.capital = 1500000;
  const r = await sell.addPnl("tw", 500);
  assert.ok(!r);
  assert.deepEqual([wrote(), settings.capital, settings.unsaved], [[], 1200100, false]);
  // 讀得到、存不進去：本金改了但還沒存，和上面那種要分得出來
  reset({ fail: /^PUT/ });
  const r2 = await sell.addPnl("tw", 500);
  assert.ok(!r2 && r2 !== r);
  assert.deepEqual([settings.capital, settings.unsaved], [1500500, true]);
  // 這台還沒存上去的本金優先，不被網站上的蓋掉
  reset(); srv.settings.capital = 1;
  assert.equal(await sell.addPnl("tw", 500), true);
  assert.equal(srv.settings.capital, 1501000);
  // 沒填本金：不動，也不算失敗
  assert.equal(await sell.addPnl("us", 500), true);
  assert.equal(srv.settings.capital_us, null);
});
