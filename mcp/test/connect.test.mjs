// 連接器登入：真正的 Worker 在本機跑，走完整的 OAuth。要先在 mcp/ 裡 npm install，沒有就略過。
import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { build, ready, start } from "./local-worker.js";

const count = (list) => list.reduce((o, x) => ({ ...o, [x]: (o[x] || 0) + 1 }), {});
const DAY = 86400;
const daysLeft = (g) => (g.expiresAt - Date.now() / 1000) / DAY;

describe("連接器", { skip: ready ? false : "mcp/ 沒有 npm install" }, () => {
  let now, legacy, w;
  before(async () => {
    now = await build();
    // 舊格式的連線（沒有記號）
    legacy = await build((s) => {
      const out = s.replace('props: { userId: "owner", pw: await passwordMark(env), record }', 'props: { userId: "owner" }');
      assert.notEqual(out, s);
      return out;
    });
  });
  const boot = async (o = {}) => { await w?.stop(); w = await start({ script: now, ...o }); return w; };
  after(() => w?.stop());

  test("登入頁：打錯 8 次要等一下，或換個網路", async () => {
    await boot();
    const words = [...Array.from({ length: 29 }, (_, i) => `wrong${i}`), "alpha-old"];
    assert.deepEqual(count(await Promise.all(words.map((p) => w.tryLogin(p, "198.51.100.9")))), { 401: 8, 429: 22 });
    assert.match(await (await w.f("/authorize", w.form({ decision: "approve", password: "x", handle: "x" }, { "cf-connecting-ip": "198.51.100.9" }))).text(), /換個網路/);
    assert.equal((await w.connect("alpha-old", "203.0.113.1")).status, 302);
  });

  test("登入頁：很忙的時候，第一次就打對照樣連得上", async () => {
    await boot();
    const nets = Array.from({ length: 120 }, (_, i) => `198.51.${i}.9`);
    assert.deepEqual(count(await Promise.all(nets.map((ip) => w.tryLogin("wrong", ip)))), { 401: 120 });
    assert.deepEqual(count(await Promise.all(nets.map((ip) => w.tryLogin("alpha-old", ip)))), { 429: 120 });
    assert.equal((await w.connect("alpha-old", "203.0.113.1")).status, 302);
  });

  test("登入頁：打錯兩次再打對，同一頁就能連上，不用重來", async () => {
    await boot();
    const c = await w.connect(["wrong1", "wrong2", "alpha-old"]);
    assert.equal(c.status, 302);
    assert.ok((await w.tools(c.access_token)).length >= 6);
  });

  test("登入頁：連按兩下「允許」，兩次都給同一個結果，連得上", async () => {
    await boot();
    const p = await w.page();
    const [a, b] = await Promise.all([p.send(p, "alpha-old", ["holdings"]), p.send(p, "alpha-old", ["holdings"])]);
    assert.deepEqual([a.status, b.status], [302, 302]);
    assert.equal(a.location, b.location);
    const t = await p.token(b.location);
    assert.ok((await w.tools(t.access_token)).some((x) => x.name === "prepare_record"));
    assert.equal((await w.grants()).length, 1);
  });

  test("登入頁：剛通過的那一頁，密碼不對或換了瀏覽器都拿不到結果", async () => {
    await boot();
    const p = await w.page();
    assert.equal((await p.send(p)).status, 302);
    assert.equal((await p.send(p, "wrong")).status, 401);
    for (const cookie of ["", p.cookie.replace(/.$/, (c) => (c === "0" ? "1" : "0"))]) {
      const r = await p.send(p, "alpha-old", [], cookie);
      assert.deepEqual([r.status, r.location], [400, null]);
    }
  });

  test("登入頁：放太久過期了，原頁換一張新的，勾的還在，再打一次密碼就連上", async () => {
    await boot();
    const p = await w.page(), kv = await w.kv();
    for (const k of (await kv.list({ prefix: "transaction:" })).keys) await kv.delete(k.name);
    const again = await p.send(p, "alpha-old", ["holdings", "money"]);
    assert.equal(again.status, 400);
    assert.match(again.html, /過期或用過了，已經換一張新的/);
    assert.equal(again.html.match(/ checked>/g).length, 2);
    assert.notEqual(again.handle, p.handle);
    const ok = await p.send(again, "alpha-old", ["holdings", "money"]);
    assert.equal(ok.status, 302);
    assert.ok((await w.tools((await p.token(ok.location)).access_token)).some((x) => x.name === "get_net_worth"));
  });

  test("換了網站密碼：用新密碼重新連接一次", async () => {
    await boot();
    const c = await w.connect("alpha-old");
    const r = await w.refresh(c);
    assert.equal((await w.rpc(r.access_token, "tools/list", {})).status, 200);
    await w.redeploy(now, "beta-new");
    const denied = await w.rpc(r.access_token, "tools/list", {});
    const plain = await w.rpc("owner:x:y", "tools/list", {}); // 套件自己的 401：Claude 靠這個標頭知道要重新登入
    assert.equal(denied.status, 401);
    assert.match(denied.headers.get("www-authenticate"), /error="invalid_token"/);
    const meta = (x) => x.headers.get("www-authenticate").match(/resource_metadata="[^"]+"/)[0];
    assert.equal(meta(denied), meta(plain));
    assert.equal((await w.refresh(r)).error, "invalid_grant");
    assert.equal((await w.grants()).length, 0);
    assert.equal((await w.connect("alpha-old")).status, 401);
    assert.equal((await w.connect("beta-new")).status, 302);
  });

  test("更新以前就連上的：不用重新連接，會續期", async () => {
    await boot({ script: legacy });
    const c = await w.connect("alpha-old");
    await w.redeploy(now);
    assert.equal((await w.rpc(c.access_token, "tools/list", {})).status, 200);
    const r = await w.refresh(c);
    assert.equal((await w.rpc(r.access_token, "tools/list", {})).status, 200);
    await w.redeploy(now, "beta-new");
    assert.equal((await w.rpc(r.access_token, "tools/list", {})).status, 401);
    assert.equal((await w.refresh(r)).error, "invalid_grant");
  });

  test("換了網站密碼：放著沒用的連線也是重新連接", async () => {
    await boot({ script: legacy });
    const [used, idle] = [await w.connect("alpha-old"), await w.connect("alpha-old")];
    await w.redeploy(now);
    assert.equal((await w.rpc(used.access_token, "tools/list", {})).status, 200); // 只有這一條在用
    await w.redeploy(now, "beta-new");
    assert.equal((await w.rpc(idle.access_token, "tools/list", {})).status, 401);
    assert.equal((await w.refresh(idle)).error, "invalid_grant");
  });

  test("有在用就不會到期：每次續期都從那天再算 60 天", async () => {
    await boot();
    const c = await w.connect("alpha-old");
    assert.ok(Math.abs(daysLeft((await w.grants())[0]) - 30) < 0.1);
    await w.refresh(c);
    assert.ok(Math.abs(daysLeft((await w.grants())[0]) - 60) < 0.1);
  });
});
