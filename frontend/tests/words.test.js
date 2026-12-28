// 不加小標、不加說明句（docs/design-rules.md）。使用者講過三次：
//   12/22「這種小標一點也不重要」、12/22「多餘的說明還有數據好多不知道看什麼」、12/27「你每次新增東西就一堆小標 我都不知道你在幹嘛」
// 掃每個 .vue 的畫面部分：看得到的灰字句子和標題都要在 words.json 裡，多一句就不過。
// 收在 <details>（按了才打開）裡的、v-if="full.on"（Claude 看的，full.js）的、class="why"（按「看更多數字」才出現）的不算；用程式組出來的字這裡看不到，要用眼睛看（design-rules.md 第 3 節）。
// 真的要加：先看 design-rules.md 第 1 節，只有「資料日期」和「會讓他看錯的事」可以；跑 UPDATE_WORDS=1 之後把原因寫在那一句後面。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, writeFileSync } from "node:fs";

const src = new URL("../src/", import.meta.url), list = new URL("./words.json", import.meta.url);
const files = readdirSync(src, { recursive: true }).map(String).map((f) => f.replaceAll("\\", "/")).filter((f) => f.endsWith(".vue")).sort();
const VOID = new Set(["br", "img", "input", "hr", "path", "circle", "rect", "line"]);
const GRAY = /(?:^|\s)(muted|foot|note|hint|sub|sec|desc|d)(?=\s|$)/, HEAD = /^(h[1-6]|legend)$/;
const han = (s) => (s.match(/[\u4e00-\u9fff]/g) || []).length;

// 一個畫面檔裡的灰字和標題。{{ }} 裡面只留引號裡的字
export function words(text) {
  const from = text.indexOf("<template>"), html = text.slice(from, text.lastIndexOf("</template>")).replace(/<!--[\s\S]*?-->/g, "");
  const out = { heads: [], gray: [] }, stack = [], tag = /<(\/?)([A-Za-z][\w-]*)((?:"[^"]*"|'[^']*'|[^"'>])*)>/g;
  const plain = (s) => s.replace(/\{\{([\s\S]*?)\}\}/g, (_, x) => ` ${[...x.matchAll(/"([^"]*)"|'([^']*)'|`([^`]*)`/g)].map((m) => (m[1] ?? m[2] ?? m[3]).replace(/\$\{[^}]*\}/g, "…")).filter((t) => han(t)).join(" ") || "…"} `).replace(/\s+/g, " ").trim();
  let at = 0, m;
  const add = (s) => { for (const x of stack) if (x.keep) x.text += s; };
  while ((m = tag.exec(html))) {
    add(html.slice(at, m.index)); at = tag.lastIndex;
    const [, close, name, attrs] = m;
    if (close) {
      const i = stack.findLastIndex((x) => x.name === name);
      if (i < 0) continue;
      for (const x of stack.splice(i)) if (x.keep) { const t = plain(x.text); if (x.keep === "heads" ? t : han(t) >= 8) out[x.keep].push(t); }
      continue;
    }
    if (attrs.trimEnd().endsWith("/") || VOID.has(name)) continue;
    const cls = /(?:^|\s)class="([^"]*)"/.exec(attrs)?.[1] || "", shut = stack.some((x) => x.shut) || name === "details" || name === "Terms" || /\bv-if="full\.on(?: &&|")/.test(attrs), held = stack.some((x) => x.keep);
    const keep = shut || held ? "" : HEAD.test(name) && !/\bhide\b/.test(cls) ? "heads" : GRAY.test(cls) ? "gray" : "";
    stack.push({ name, keep, shut, text: "" });
  }
  return out;
}

test("看得懂畫面檔：灰字、標題、收起來的不算", () => {
  const x = words('<template><h2>標題</h2><p class="muted small">這一句是多出來的說明 {{ a ? "還沒填現金" : b }}</p><p class="muted">12/24 收盤</p><details class="how"><summary>怎麼算的</summary><p class="muted">收起來的說明不算在裡面</p></details><div v-if="full.on && x"><h3>Claude 看的標題</h3></div><p class="muted">外面 <b>粗體的字也要算進來</b></p></template><script>');
  assert.deepEqual(x, { heads: ["標題"], gray: ["這一句是多出來的說明 還沒填現金", "外面 <b>粗體的字也要算進來".replace("<b>", "")] });
});

test("沒有多出來的小標和灰字說明（docs/design-rules.md）", () => {
  const now = Object.fromEntries(files.map((f) => [f, words(readFileSync(new URL(f, src), "utf-8"))]));
  const old = JSON.parse(readFileSync(list, "utf-8"));
  if (process.env.UPDATE_WORDS) {
    const next = {};
    for (const [f, x] of Object.entries(now)) if (x.heads.length || x.gray.length) next[f] = { heads: x.heads, gray: Object.fromEntries(x.gray.map((t) => [t, old[f]?.gray?.[t] || ""])) };
    writeFileSync(list, `${JSON.stringify(next, null, 1)}\n`);
    return;
  }
  const extra = [];
  for (const [f, x] of Object.entries(now)) {
    const left = [...(old[f]?.heads || [])];
    for (const t of x.heads) { const i = left.indexOf(t); if (i < 0) extra.push(`${f} 多一個標題：「${t}」`); else left.splice(i, 1); }
    for (const t of x.gray) if (!(t in (old[f]?.gray || {}))) extra.push(`${f} 多一句灰字：「${t}」`);
  }
  assert.deepEqual(extra, [], `\n使用者講過三次不要一直加小標和說明句。先看 docs/design-rules.md，想辦法讓名稱和數字自己看得懂。\n${extra.join("\n")}\n`);
  const bare = Object.entries(old).flatMap(([f, x]) => Object.entries(x.gray).filter(([, why]) => !why).map(([t]) => `${f}：「${t}」`));
  assert.deepEqual(bare, [], `\n留下來的每一句灰字都要寫為什麼留（資料日期、會讓他看錯的事）：\n${bare.join("\n")}\n`);
});
