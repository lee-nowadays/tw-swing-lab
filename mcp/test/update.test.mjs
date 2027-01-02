// 連接器的每日更新：什麼時候要跑、跑到哪裡。真正的 Worker 在本機跑，GitHub 和後端是假的。沒有在 mcp/ npm install 就略過。
import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { build, ready, start } from "./local-worker.js";

describe("連接器：每日更新", { skip: ready ? false : "mcp/ 沒有 npm install" }, () => {
  let script, w;
  before(async () => { script = await build(); });
  const boot = async (o = {}) => { await w?.stop(); w = await start({ script, ...o }); return w; };
  after(() => w?.stop());

  for (const details of [true, false]) {
    test(`更新跑到哪裡：說的是自己按的那次，不是後來別人按的（GitHub ${details ? "有" : "沒"}給編號）`, async () => {
      await boot({ details });
      const { access_token: at } = await w.connect("alpha-old");
      const { job } = await w.call(at, "run_daily_update", { force: true });
      assert.equal(job.id, details ? 100 : null);
      for (let i = 1; i <= 3; i++) w.world.addRun(Date.now() + i * 60e3, "success");
      let s = await w.call(at, "get_update_status");
      assert.deepEqual([s.status, s.ok, s.url], ["failure", false, "u/100"]);
      for (let i = 4; i <= 9; i++) w.world.addRun(Date.now() + i * 60e3, "success"); // 清單只看得到最近幾次時會被擠掉
      s = await w.call(at, "get_update_status");
      assert.deepEqual([s.status, s.finished, s.url], ["failure", true, "u/100"]);
    });
  }

  test("今天那次沒做完：照樣開始；做完了、或不知道，不重跑", async () => {
    await boot();
    const { access_token: at } = await w.connect("alpha-old");
    const { complete, ...unknown } = w.world.lastRun;
    for (const lastRun of [{ ...unknown, complete: true }, { ...unknown, complete: null }, unknown]) {
      w.world.lastRun = lastRun;
      assert.equal((await w.call(at, "run_daily_update")).already_done, true);
    }
    assert.equal(w.world.dispatched, 0);
    w.world.lastRun = { ...unknown, complete: false };
    assert.equal((await w.call(at, "run_daily_update")).started, true);
    assert.equal(w.world.dispatched, 1);
  });

  test("get_today 的說明有寫也含持股的狀態", async () => {
    await boot();
    const { access_token: at } = await w.connect("alpha-old");
    assert.match((await w.tools(at)).find((t) => t.name === "get_today").description, /持股代號和報酬率/);
  });
});
