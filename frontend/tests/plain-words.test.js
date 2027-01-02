// 正詞表（docs/words.md）：「不要用」那一欄用 `框` 起來的詞，不能出現在畫面上。使用者 2027/1/2「一進去就看到賺賠，沒有人會這樣說」。
// 要加字、改字：改 docs/words.md 就好，這支測試直接讀那份表。不擋的地方也寫在那份表的最後。
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { plainReason } from "../src/paper.js";

const root = new URL("../../", import.meta.url), read = (f) => readFileSync(new URL(f, root), "utf-8");

// [{ bad, use }]：表格每一列第 2 欄是用的詞，第 3 欄框起來的是不要用的詞
export const table = (md) => md.split("\n").filter((l) => /^\|(?!---)/.test(l)).map((l) => l.split("|").slice(1, -1).map((x) => x.trim()))
  .filter((c) => c.length === 5).flatMap(([, use, bad]) => [...bad.matchAll(/`([^`]+)`/g)].map((m) => ({ bad: m[1], use })));
// 拿掉註解（行數不變）
const noJs = (t) => t.replace(/<!--[\s\S]*?-->|\/\*[\s\S]*?\*\//g, (x) => x.replace(/[^\n]/g, "")).replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");
const noPy = (t) => t.replace(/"""[\s\S]*?"""/g, (x) => x.replace(/[^\n]/g, "")).replace(/(^|\s)#\s.*$/gm, "$1");
const LOCKED = ["paper.py", "daily.py"], SPOKEN = ["hear.py"];

function files() {
  const tree = (dir, ok) => readdirSync(new URL(dir, root), { recursive: true }).map((x) => `${dir}${String(x).replaceAll("\\", "/")}`).filter(ok);
  const py = readdirSync(new URL("src/twswing/web/", root)).map(String).filter((f) => f.endsWith(".py") && !LOCKED.includes(f) && !SPOKEN.includes(f)).map((f) => `src/twswing/web/${f}`);
  return [...tree("frontend/src/", (f) => /\.(vue|js)$/.test(f)), ...tree("frontend/functions/", (f) => f.endsWith(".js")), "frontend/index.html", ...tree("mcp/src/", (f) => f.endsWith(".js")),
    ...py, ...["sitenames", "siteinfo", "forwardsite"].map((f) => `src/twswing/${f}.py`)].filter((f) => existsSync(new URL(f, root)));
}

test("正詞表讀得到，同一個詞不會又要用又不要用", () => {
  const t = table(read("docs/words.md"));
  assert.ok(t.length > 60, `只讀到 ${t.length} 個`);
  for (const w of ["賺賠", "持倉", "假錢", "一直抱"]) assert.ok(t.some((x) => x.bad === w), w);
  const use = table(read("docs/words.md")).map((x) => x.use.replace(/（[^）]*）/g, "")).join("\n");
  assert.deepEqual(t.filter((x) => use.includes(x.bad)).map((x) => x.bad), []);
  assert.deepEqual(table("| a | 損益 | `賺賠`、盈虧 | b | c |"), [{ bad: "賺賠", use: "損益" }]);
});

test("畫面上沒有正詞表「不要用」的詞", () => {
  const t = table(read("docs/words.md")), hit = [];
  for (const f of files()) {
    const py = f.endsWith(".py"), raw = read(f).split("\n");
    (py ? noPy : noJs)(raw.join("\n")).split("\n").forEach((l, i) => {
      if (/\/g?, "/.test(l) && /paper\.js$/.test(f) || raw[i].includes("正詞表：可以")) return; // plainReason：把鎖住的檔存的舊字換掉的對照
      for (const { bad, use } of t) if (l.includes(bad)) hit.push(`${f}:${i + 1}「${bad}」→ ${use}`);
    });
  }
  assert.deepEqual(hit, [], `\n這些詞在 docs/words.md 的「不要用」裡：\n${hit.join("\n")}\n`);
});

test("模擬帳戶存著的原因：畫面上換成正詞表的說法，數字不動，其他字照原樣", () => {
  for (const s of ["跟規則 70%", "跌深收復，這一份固定拿 00631L", "ETF 規則：拿 現金", "ETF 換檔規則", "固定 0050"]) {
    const x = plainReason(s);
    for (const old of ["跟規則", "跌深收復", "固定拿", "換檔", "拿 "]) assert.ok(!x.includes(old), `${s} → ${x}`);
    assert.deepEqual(x.match(/\d+%?/g), s.match(/\d+%?/g), `${s} → ${x}`);
  }
  assert.equal(plainReason("停損"), "停損");
  assert.deepEqual([plainReason(null), plainReason(undefined)], ["", ""]);
});
