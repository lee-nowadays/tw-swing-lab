// 三版共用的小零件（不綁畫面怎麼排）：建元素、數字欄、日期欄、找股票、確認、訊息、滑出面板、網站外框。
window.UI = (() => {
"use strict";
const H = window.HC;
// el("div.card", { onclick, "aria-label": "…" }, 子元素或文字…)；null、false 略過
function el(tag, props, ...kids) {
  if (props instanceof Node || typeof props !== "object" || props === null || Array.isArray(props)) { kids.unshift(props); props = {}; }
  const [name, ...cls] = tag.split(".");
  const n = document.createElement(name || "div");
  if (cls.length) n.className = cls.join(" ");
  if (name === "button") n.type = "button";
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "class") n.className += ` ${v}`;
    else if (k in n && !/^(style|list|form)$/.test(k) && !k.includes("-")) n[k] = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  n.append(...kids.flat(Infinity).filter((x) => x != null && x !== false).map((x) => (x instanceof Node ? x : String(x))));
  return n;
}
const PATHS = {
  plus: "M12 5v14M5 12h14", close: "M6 6l12 12M18 6L6 18", back: "M15 5l-7 7 7 7", next: "M9 5l7 7-7 7", down: "M5 9l7 7 7-7", up: "M5 15l7-7 7 7",
  edit: "M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4", calendar: "M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zM4 10h16M8 3v4M16 3v4",
  chart: "M3 20h18M6 16l4-5 3 3 5-7", check: "M5 12.5l4.5 4.5L19 7.5", warn: "M12 4L2.8 19.5h18.4zM12 10v4M12 16.8v.2", more: "M5 12h.01M12 12h.01M19 12h.01",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13", search: "M17 11a6 6 0 1 1-12 0 6 6 0 0 1 12 0zM20 20l-4.5-4.5", filter: "M4 5h16l-6 7v6l-4 2v-8z",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0", minus: "M5 12h14", bell: "M6 17V11a6 6 0 0 1 12 0v6l1.5 2h-15zM10 21h4",
};
function icon(name, size = 20) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", class: "ic" })) s.setAttribute(k, v);
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", PATHS[name]);
  s.append(p);
  return s;
}
let uid = 0;
// 欄位外框：標題、輸入框、後面的單位或按鈕、錯誤寫在標題那一行
function field(label, input, tail) {
  const id = `f${++uid}`;
  input.id = id;
  const cap = el("label.cap", { htmlFor: id }, label);
  const root = el("div.f", cap, el("div.box", input, tail));
  return { root, setError(t) { cap.textContent = t ? `${label}：${t}` : label; root.classList.toggle("bad", !!t); if (t) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid"); } };
}
const selectOnce = (input) => { let fresh = false; input.addEventListener("focus", () => { fresh = true; }); input.addEventListener("click", () => { if (fresh) input.select(); fresh = false; }); };
// 數字欄：get() 空白是 null、看不懂是 NaN。quick：[["全部", 3000], ["收盤價", 40]] 放在欄位裡右邊，按了直接填
function numField({ label, unit = "", int = false, min = 0, max, value = null, placeholder = "", quick = [], onInput = () => {} }) {
  const input = el("input", { type: "text", inputMode: int ? "numeric" : "decimal", autocomplete: "off", placeholder, value: value ?? "" });
  const problem = () => H.numberProblem(H.cleanNumber(input.value), { int, min, max });
  const f = field(label, input, el("span.tail", quick.map(([t, v]) => el("button.mini", { onclick: () => { api.set(v); onInput(api.get()); } }, t)), unit && el("i", unit)));
  const api = { root: f.root, input, label, problem, setError: f.setError, focus: () => input.focus(),
    get: () => { const t = H.cleanNumber(input.value); return !t ? null : problem() ? NaN : Number(t); },
    set: (v) => { input.value = v ?? ""; f.setError(""); } };
  selectOnce(input);
  const typed = () => { f.setError(problem()); onInput(api.get()); };
  input.addEventListener("input", (e) => { if (!e.isComposing) typed(); });
  input.addEventListener("compositionend", typed); // 中文輸入法打的全形數字
  input.addEventListener("blur", () => { if (!problem()) input.value = H.cleanNumber(input.value); });
  return api;
}
const BAD_DAY = "看不懂，或在今天之後";
const slash = (iso) => (iso ? String(iso).slice(0, 10).replaceAll("-", "/") : "");
// 日期欄：可以直接打（20251224、114/12/24、12/24），也可以按月曆；get() 空白是 null、看不懂或在今天之後是 ""
function dateField({ label = "日期", value = null, onInput = () => {} }) {
  const input = el("input", { type: "text", inputMode: "numeric", autocomplete: "off", placeholder: "例如 20251224", value: slash(value) });
  const btn = el("button.icon", { "aria-label": `${label}：開月曆`, "aria-expanded": "false", onclick: () => (cal ? closeCal() : openCal()) }, icon("calendar"));
  const f = field(label, input, el("span.tail", btn));
  let cal = null, y, m;
  const get = () => H.parseDay(input.value, H.TODAY);
  const api = { root: f.root, input, label, setError: f.setError, focus: () => input.focus(), get, set: (v) => { input.value = slash(v); f.setError(""); } };
  // 點到月曆外面、按 Esc 就收起來
  const away = (e) => { if (!f.root.contains(e.target)) closeCal(); };
  function closeCal() { document.removeEventListener("pointerdown", away); cal?.remove(); cal = null; btn.setAttribute("aria-expanded", "false"); }
  function openCal() { [y, m] = (get() || H.TODAY).split("-").map(Number); cal = el("div.cal", { role: "group", "aria-label": "月曆" }); f.root.append(cal); btn.setAttribute("aria-expanded", "true"); draw(); document.addEventListener("pointerdown", away);
    const box = cal.getBoundingClientRect(); // 欄位在左邊時往右展開，不要跑出畫面
    if (box.left < 8) cal.style.right = `${box.left - 8}px`;
    cal.scrollIntoView({ block: "nearest" }); }
  function step(n, name) {
    const d = new Date(Math.min(Date.UTC(y, m - 1 + n, 1), Date.parse(`${H.TODAY.slice(0, 7)}-01`)));
    y = d.getUTCFullYear(); m = d.getUTCMonth() + 1; draw();
    (cal.querySelector(`[aria-label="${name}"]:not(:disabled)`) || cal.querySelector("button:not(:disabled)")).focus();
  }
  function draw() {
    const first = new Date(Date.UTC(y, m - 1, 1)).getUTCDay(), days = new Date(Date.UTC(y, m, 0)).getUTCDate(), now = get();
    const iso = (d) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const nav = (n, name, ic) => el("button.icon", { "aria-label": name, disabled: n > 0 && iso(28).slice(0, 7) >= H.TODAY.slice(0, 7), onclick: () => step(n, name) }, ic);
    cal.replaceChildren(el("div.calhead", nav(-12, "前一年", "«"), nav(-1, "上個月", icon("back", 18)), el("b", `${y} 年 ${m} 月`), nav(1, "下個月", icon("next", 18)), nav(12, "後一年", "»")),
      el("div.days", [..."日一二三四五六"].map((d) => el("i", d)), Array.from({ length: first }, () => el("i")),
        Array.from({ length: days }, (_, i) => el("button", { class: iso(i + 1) === now ? "on" : "", disabled: iso(i + 1) > H.TODAY, "aria-label": `${m} 月 ${i + 1} 日`,
          onclick: () => { api.set(iso(i + 1)); closeCal(); btn.focus(); onInput(get()); } }, i + 1))));
  }
  f.root.addEventListener("keydown", (e) => { if (e.key === "Escape" && cal) { e.stopPropagation(); closeCal(); btn.focus(); } });
  selectOnce(input);
  input.addEventListener("input", () => { f.setError(""); if (/^\d{8}$/.test(input.value.trim()) && get()) input.value = slash(get()); onInput(get()); });
  input.addEventListener("blur", () => { const d = get(); f.setError(d === "" ? BAD_DAY : ""); if (d) input.value = slash(d); });
  return api;
}
// 找股票：打代號或名稱，下面列出來點。get() → { text, stock }（stock 是點過或打得完全一樣的那檔）
function stockField({ label = "股票", placeholder = "代號或名稱", onPick = () => {}, onInput = () => {} } = {}) {
  const listId = `list${++uid}`;
  const input = el("input", { type: "text", autocomplete: "off", placeholder, role: "combobox", "aria-expanded": "false", "aria-controls": listId });
  input.setAttribute("spellcheck", "false");
  const f = field(label, input), list = el("div.picklist", { id: listId, role: "listbox", hidden: true });
  f.root.append(list);
  let picked = null, at = -1;
  const show = (on) => { list.hidden = !on; input.setAttribute("aria-expanded", String(on)); if (!on) mark(-1); };
  // 上下鍵選到的那個
  function mark(i) {
    at = i;
    [...list.children].forEach((b, k) => b.setAttribute("aria-selected", String(k === i)));
    if (i >= 0) input.setAttribute("aria-activedescendant", list.children[i].id); else input.removeAttribute("aria-activedescendant");
  }
  const pick = (s) => { picked = s; input.value = s.stock_id; show(false); f.setError(""); onPick(s); };
  const draw = () => { const hits = H.search(input.value); list.replaceChildren(...hits.map((s, i) => el("button", { id: `${listId}-${i}`, role: "option", tabIndex: -1, onmousedown: (e) => e.preventDefault(), onclick: () => pick(s) }, el("b", s.stock_id), el("span", s.name), el("i", s.close == null ? "沒有收盤價" : H.price(s.close))))); show(hits.length > 0); };
  input.addEventListener("input", () => { picked = null; f.setError(""); draw(); onInput(input.value); });
  input.addEventListener("keydown", (e) => { if (e.key === "Escape" && !list.hidden) { e.stopPropagation(); show(false); }
    const n = list.children.length;
    if (/^Arrow(Down|Up)$/.test(e.key) && !list.hidden) { e.preventDefault(); mark((at + (e.key === "ArrowDown" ? 1 : at < 0 ? 0 : -1) + n) % n); }
    if (e.key === "Enter" && !list.hidden) { if (at >= 0) { e.preventDefault(); list.children[at].click(); } else { const s = H.resolve(input.value); if (s) { e.preventDefault(); pick(s); } } } });
  input.addEventListener("focus", () => { if (input.value && !picked) draw(); });
  input.addEventListener("blur", () => setTimeout(() => show(false), 150));
  return { root: f.root, input, label, setError: f.setError, focus: () => input.focus(), pick, get: () => ({ text: input.value.trim(), stock: picked || H.resolve(input.value) }) };
}
// 一次檢查幾個欄位，有錯就標出來並停在第一個；回傳可不可以存。must：不能空白的
function check(fields, must = []) {
  let bad = null;
  for (const x of fields) {
    const v = x.get(), t = v === "" ? BAD_DAY : Number.isNaN(v) ? x.problem() : v == null && must.includes(x) ? "要填" : "";
    x.setError(t);
    if (t) bad ||= x;
  }
  bad?.focus();
  return !bad;
}
// 蓋在上面的面板：side 是 "bottom"（手機從下面滑上來）、"right"（電腦右邊）、"center"。回傳 { root, close }
const stack = [];
function overlay({ title, body, side = "bottom", onClose = () => {}, cls = "" }) {
  const back = document.activeElement, id = `ov${++uid}`;
  const close = () => { if (!stack.includes(me)) return; stack.splice(stack.indexOf(me), 1); shade.remove(); document.body.classList.toggle("locked", stack.length > 0); back?.focus?.(); onClose(); };
  const box = el(`div.sheet.${side}`, { role: "dialog", "aria-modal": "true", "aria-labelledby": id, tabIndex: -1, class: cls },
    el("header", el("h2", { id }, title), el("button.icon", { "aria-label": "關閉", onclick: close }, icon("close"))), el("div.sheetbody", body));
  const shade = el("div.shade", { onmousedown: (e) => { if (e.target === shade) close(); } }, box);
  const me = { root: box, close, setTitle: (t) => { box.querySelector("h2").textContent = t; } };
  document.body.append(shade);
  document.body.classList.add("locked");
  stack.push(me);
  box.focus();
  return me;
}
document.addEventListener("keydown", (e) => {
  const top = stack.at(-1);
  if (!top) return;
  if (e.key === "Escape") { e.preventDefault(); top.close(); }
  if (e.key === "Tab") {
    const f = [...top.root.querySelectorAll("button:not(:disabled), input, select, a[href]")].filter((x) => !x.closest("[hidden]"));
    const i = f.indexOf(document.activeElement);
    if (e.shiftKey ? i <= 0 : i === f.length - 1) { e.preventDefault(); f.at(e.shiftKey ? -1 : 0)?.focus(); }
  }
});
// 確認：await ask("刪掉這筆？", { yes: "刪掉", danger: true })
function ask(text, { title = "確認一下", yes = "確定", no = "取消", danger = false } = {}) {
  return new Promise((ok) => {
    let v = false;
    const o = overlay({ title, side: "center", onClose: () => ok(v), body: [el("p.asktext", text), el("div.actions", el(`button.btn.${danger ? "danger" : "main"}`, { onclick: () => { v = true; o.close(); } }, yes), el("button.btn", { onclick: () => o.close() }, no))] });
  });
}
// 做完一件事的回報：畫面下面一條，6 秒後收起來；action：["算進去", fn]，有 action 就不自動收
const said = el("div.said", { role: "status" });
function toast(text, ...actions) {
  if (!said.isConnected) document.body.append(said);
  const t = el("div.toast", el("span", text), actions.map(([name, fn]) => el("button", { onclick: () => { t.remove(); fn?.(); } }, name)),
    el("button.icon", { "aria-label": "關掉", onclick: () => t.remove() }, icon("close", 18)));
  said.replaceChildren(t);
  if (!actions.length) setTimeout(() => t.remove(), 6000);
  return t;
}
// 網站外框：上面「我的」分頁、下面（電腦在左邊）四格導覽；只有畫面，點了不會換頁。回傳放內容的 <main>
function shell() {
  const nav = [["chart", "市場"], ["filter", "選股"], ["search", "個股"], ["user", "我的"]];
  const main = el("main", el("div.metabs", ["今天", "模擬帳戶", "持倉", "部位分析", "策略回測"].map((t) => el("span", { class: t === "持倉" ? "on" : "" }, t))));
  document.body.append(main, el("nav.tabs", { "aria-label": "頁面" }, nav.map(([i, t]) => el("span", { class: t === "我的" ? "on" : "" }, icon(i, 24), el("i", t)))));
  const page = el("div.page");
  main.append(page);
  return page;
}
// 網址 #情境.畫面，例如 #warn.detail；換情境整頁重畫。boot(start)：start({ scene, view })
function boot(start) {
  const go = () => { const [scene, view = ""] = location.hash.slice(1).split("."); stack.slice().forEach((o) => o.close()); document.querySelector(".toast")?.remove(); H.load(scene || "normal"); start({ scene: scene || "normal", view }); };
  window.addEventListener("hashchange", go);
  go();
}
return { el, icon, field, numField, dateField, stockField, check, overlay, ask, toast, shell, boot, slash };
})();
