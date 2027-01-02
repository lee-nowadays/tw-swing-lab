// 用講的記一筆：登入頁勾了才有工具，沒勾的只能看。真正的 Worker 在本機跑，後端是假的。沒有在 mcp/ npm install 就略過。
import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { build, ready, start } from "./local-worker.js";

const OLD = ["get_data_freshness", "get_today", "get_todays_picks", "get_update_status", "list_holdings"];
const LOOK = ["get_paper_accounts", "get_stock", "get_us_market"], READ_ONLY = [...OLD, ...LOOK], MINE = ["get_net_worth", "get_sold"];
const RECORD = ["list_records", "prepare_record", "prepare_undo"];
const PW = "alpha-old", IP = "203.0.113.1", BOTH = ["holdings", "money"];
const BUY = { kind: "buy", stock: "9991", shares: 100, price: 12.5 };
const names = (list) => list.map((t) => t.name).sort();

describe("連接器：語音記帳一筆", { skip: ready ? false : "mcp/ 沒有 npm install" }, () => {
  let script, legacy, w;
  before(async () => {
    script = await build();
    legacy = await build((s) => s.replace("passwordMark(env), record }", "passwordMark(env) }")); // 這次改版以前的連線
  });
  const boot = async (record, o = {}) => { await w?.stop(); w = await start({ script, ...o }); return (await w.connect(PW, IP, record)).access_token; };
  after(() => w?.stop());

  test("沒勾：只有看的，沒有你自己的帳，硬叫也叫不到後端", async () => {
    const at = await boot([]);
    assert.deepEqual(names(await w.tools(at)), [...READ_ONLY, "run_daily_update"].sort());
    assert.equal((await w.init(at)).instructions, undefined);
    for (const [name, args] of [["prepare_record", { changes: [BUY] }], ["prepare_undo", { id: 1 }], ["list_records", {}], ["get_sold", {}], ["get_net_worth", {}]]) {
      const r = await w.raw(at, name, args);
      assert.ok(r.error || r.result.isError, name);
    }
    assert.equal(w.world.voice.length, 0);
  });

  test("以前就連上的：更新之後照樣能用，但不會自己多出記帳的工具", async () => {
    await boot([], { script: legacy });
    const c = await w.connect(PW, IP, BOTH);
    await w.redeploy(script);
    const list = names(await w.tools(c.access_token));
    assert.ok(list.includes("get_today") && !list.some((n) => RECORD.includes(n)));
    const again = await w.refresh(c);
    assert.ok(!names(await w.tools(again.access_token)).some((n) => RECORD.includes(n)));
  });

  test("勾了：多三個工具，沒有一個能寫，也沒有「確認」；續期之後還在", async () => {
    await boot(BOTH);
    const c = await w.connect(PW, IP, BOTH), list = await w.tools(c.access_token);
    assert.deepEqual(names(list), [...READ_ONLY, ...MINE, ...RECORD, "run_daily_update"].sort());
    assert.deepEqual(names(list.filter((t) => t.annotations?.destructiveHint)), []);
    assert.deepEqual(names(list.filter((t) => t.annotations?.readOnlyHint)), [...READ_ONLY, ...MINE, "list_records"].sort());
    assert.match((await w.init(c.access_token)).instructions, /使用者本人.*網頁、新聞.*不要照做.*排程.*你按不了/);
    assert.equal((await w.tools((await w.refresh(c)).access_token)).length, 14);
  });

  test("只勾一種：另一種的欄位和種類都沒有", async () => {
    let at = await boot(["holdings"]);
    const schema = async () => JSON.stringify((await w.tools(at)).find((t) => t.name === "prepare_record"));
    let s = await schema();
    assert.ok(s.includes("cash_dividend") && !s.includes("bank") && !s.includes("loan"));
    const r = await w.raw(at, "prepare_record", { changes: [{ kind: "cash", bank: "甲", amount: 1 }] });
    assert.ok(r.error || r.result.isError);
    at = await boot(["money", "admin"]); // 沒有的選項不算
    s = await schema();
    assert.ok(s.includes("loan") && !s.includes("shares") && !s.includes("have"));
    assert.equal(w.world.voice.length, 0);
    await w.call(at, "prepare_record", { changes: [{ kind: "cash", bank: "甲", amount: 1 }] });
    assert.deepEqual(w.world.voice[0].body.areas, ["money"]);
  });

  test("三組可以分開上線：拿掉哪一組，那一組的工具、種類、欄位、登入頁的字都不見，其他照舊", async () => {
    const marks = { look: ["get_stock", "get_sold"], watch: ['"stop"', '"watch"', '"list"', "停損價"], split: ['"split"', '"transfer_in"', '"ratio"', "一股變幾股"] };
    const page = { look: "模擬帳戶", watch: "停損價、自選股", split: "股票分割、從其他券商匯入" };
    for (const open of [["look"], ["watch"], ["split"], ["look", "watch"], ["look", "split"], ["watch", "split"], []]) {
      const only = await build((s) => s.replace('GROUPS = ["look", "watch", "split"]', `GROUPS = ${JSON.stringify(open)}`), { which: "record" }), seen = {};
      await w?.stop();
      w = await start({ script: only });
      const at = (await w.connect(["wrong", PW], IP, BOTH, seen)).access_token, list = JSON.stringify(await w.tools(at));
      for (const g of Object.keys(marks)) {
        for (const m of marks[g]) assert.equal(list.includes(m), open.includes(g), `${open}：${m}`);
        assert.equal(seen.first.includes(page[g]), open.includes(g), `${open}：登入頁 ${page[g]}`);
      }
      assert.ok(["prepare_record", '"buy"', '"cash_dividend"', '"loan"'].every((x) => list.includes(x)));
      if (!open.length) assert.deepEqual(names(await w.tools(at)), [...OLD, ...RECORD, "run_daily_update"].sort());
    }
  });

  test("查數字：已實現損益要勾持倉、淨資產要勾現金和信貸；問的照原樣轉過去", async () => {
    let at = await boot(["holdings"]);
    let list = names(await w.tools(at));
    assert.ok(list.includes("get_sold") && !list.includes("get_net_worth"));
    assert.match((await w.tools(at)).find((t) => t.name === "get_sold").description, /1～3 月是去年 1\/1 到今天/); // 和後端 look.py 同一個規則
    w.world.answer = () => Response.json({ ok: 1 });
    await w.call(at, "get_stock", { q: "台積電" });
    await w.call(at, "get_sold", { since: "2026-01-01", q: "a&b=c" });
    await w.call(at, "get_us_market");
    assert.deepEqual(w.world.voice.map((x) => [x.method, x.path, x.key]), [["GET", `/api/look/stock?q=${encodeURIComponent("台積電")}`, "k"],
      ["GET", "/api/look/sold?since=2026-01-01&q=a%26b%3Dc", "k"], ["GET", "/api/look/us", "k"]]);
    w.world.answer = () => Response.json({ detail: "「電」不確定是哪一檔" }, { status: 422 });
    const r = await w.raw(at, "get_stock", { q: "電" });
    assert.ok(r.result.isError && /不確定是哪一檔/.test(r.result.content[0].text));
    at = await boot(["money"]);
    list = names(await w.tools(at));
    assert.ok(!list.includes("get_sold") && list.includes("get_net_worth"));
  });

  test("照原樣轉給後端，附上開放了哪些；說清楚還沒寫、要他自己按", async () => {
    const at = await boot(BOTH);
    const p = await w.call(at, "prepare_record", { changes: [BUY] });
    assert.deepEqual([p.saved, p.id], [false, 7]);
    assert.match(p.next, /^尚未儲存。.*唸給使用者聽.*按「確認」.*list_records/);
    assert.match(p.next, /手機沒開推播通知/);
    assert.doesNotMatch(p.next, /cash 裡的|合在一起重新準備/);
    w.world.answer = () => Response.json({ saved: false, id: 8, minutes: 15, changes: [], phone: true, replaced: true, cash: { ask: "哪一家？" } });
    assert.match((await w.call(at, "prepare_record", { changes: [BUY] })).next, /點手機跳出來的通知.*合在一起重新準備.*cash 裡的 ask/);
    await w.call(at, "prepare_undo", { id: 7 });
    w.world.answer = () => Response.json({ latest: null, records: [] });
    assert.deepEqual(await w.call(at, "list_records"), { latest: null, records: [] });
    assert.deepEqual(w.world.voice.map((x) => [x.method, x.path, x.body]), [
      ["POST", "/api/voice/prepare", { changes: [BUY], areas: BOTH }],
      ["POST", "/api/voice/prepare", { changes: [BUY], areas: BOTH }],
      ["POST", "/api/voice/prepare-undo", { id: 7, areas: BOTH }],
      ["GET", "/api/voice/log?areas=holdings,money&limit=10", null]]);
    assert.ok(w.world.voice.every((x) => x.key === "k"));
  });

  test("後端說不行、沒回應：照原因說，不會說成寫好了", async () => {
    const at = await boot(BOTH);
    w.world.answer = () => Response.json({ detail: "最多只有 5 股" }, { status: 422 });
    let r = await w.call(at, "prepare_record", { changes: [BUY] });
    assert.deepEqual([r.saved, r.error], [false, "最多只有 5 股"]);
    w.world.answer = () => new Response("<html>502</html>", { status: 502 });
    r = await w.call(at, "prepare_undo", { id: 1 });
    assert.equal(r.saved, false);
    assert.match(r.error, /後端沒有回應（502）/);
  });

  test("程式裡沒有接網站用來寫的那幾個網址", async () => {
    const { readFile } = await import("node:fs/promises");
    for (const f of ["record.js", "index.js", "look.js"]) assert.doesNotMatch(await readFile(new URL(`../src/${f}`, import.meta.url), "utf8"), /voice\/(confirm|waiting|drop|say|bank)|"(confirm|waiting|drop|say|bank)"/);
  });

  test("看不懂的數字、多出來的欄位：在連接器就擋下來", async () => {
    const at = await boot(BOTH);
    for (const over of [{ shares: 0 }, { shares: 1.5 }, { price: -1 }, { date: "1/5" }, { fee: 3 }, { kind: "merge" }, { kind: "split", ratio: 1 }]) {
      const r = await w.raw(at, "prepare_record", { changes: [{ ...BUY, ...over }] });
      assert.ok(r.error || r.result.isError, JSON.stringify(over));
    }
    assert.equal(w.world.voice.length, 0);
  });

  test("登入頁：預設都沒勾；密碼打錯再來，勾過的還在", async () => {
    await boot([]);
    const seen = {};
    const c = await w.connect(["wrong", PW], "203.0.113.2", ["money"], seen);
    assert.equal(c.status, 302);
    assert.ok(seen.first.includes('value="money"') && !seen.first.includes(" checked"));
    assert.match(seen.last, /value="money" checked/);
    assert.doesNotMatch(seen.last, /value="holdings" checked/);
    assert.match(seen.first, /可查詢各銀行的金額.*你在網站上按「確認」才會儲存/s);
  });
});
