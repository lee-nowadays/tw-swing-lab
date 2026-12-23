// 選股表、自選股：幾個頁面共用，載入一次就好
import { reactive } from "vue";
import { api, onFresh } from "../../api.js";

let screenerPromise = null;
onFresh(() => { screenerPromise = null; });
let screenerAt = 0;
// 開著分頁過夜也會換新：載入超過 30 分鐘就重抓（獨立審查 d-2）
export function getScreener() {
  if (!screenerPromise || Date.now() - screenerAt > 30 * 60 * 1000) {
    screenerAt = Date.now();
    screenerPromise = api.get("/screener").then((s) => {
      const rows = s.data.map((v) => Object.fromEntries(s.cols.map((k, i) => [k, v[i]])));
      return { date: s.date, rev_month: s.rev_month, rev_coverage: s.rev_coverage, credit_date: s.credit_date,
        credit_run: s.credit_run, rows, byId: new Map(rows.map((r) => [r.id, r])) };
    }).catch((e) => { screenerPromise = null; throw e; });
  }
  return screenerPromise;
}

// 自選股：存在網站上，換手機、電腦都看得到；可以分好幾組（使用者 12/22）
// watch.ids＝現在選的那一組（☆ 加進、移出的也是這一組）；選哪一組記在這台裝置
export const watch = reactive({
  lists: [], cur: 0, loaded: false,
  get ids() { return this.lists[this.cur]?.ids || []; },
  get name() { return this.lists[this.cur]?.name || ""; },
});
let watchPromise = null;
const CUR_KEY = "watch_cur";
function setLists(lists) {
  watch.lists = lists;
  const saved = Number(localStorage.getItem(CUR_KEY) || 0);
  watch.cur = Math.min(Math.max(0, watch.cur || saved), lists.length - 1);
}
export function loadWatch() {
  if (!watchPromise) {
    watchPromise = api.get("/watchlists").then((w) => { setLists(w.lists); watch.loaded = true; })
      .catch((e) => { watchPromise = null; throw e; });
  }
  return watchPromise;
}
export function pickList(i) {
  watch.cur = i;
  try { localStorage.setItem(CUR_KEY, String(i)); } catch { /* 略過 */ }
}
async function save(next) {
  const before = watch.lists;
  watch.lists = next;
  try { setLists((await api.put("/watchlists", { lists: next })).lists); }
  catch (e) { watch.lists = before; throw e; }
}
export function toggleWatch(id) {
  const next = watch.lists.map((l, i) => (i !== watch.cur ? l
    : { ...l, ids: l.ids.includes(id) ? l.ids.filter((x) => x !== id) : [...l.ids, id] }));
  return save(next);
}
// 這檔在哪幾組
export const groupsOf = (id) => watch.lists.filter((l) => l.ids.includes(id)).map((l) => l.name);
export async function addList(name) {
  const n = String(name || "").trim();
  if (!n) return;
  if (watch.lists.some((l) => l.name === n)) throw new Error("已經有這個組名");
  await save([...watch.lists, { name: n, ids: [] }]);
  pickList(watch.lists.length - 1);
}
export async function renameList(i, name) {
  const n = String(name || "").trim();
  if (!n || watch.lists.some((l, k) => k !== i && l.name === n)) throw new Error("組名不能空白或重複");
  await save(watch.lists.map((l, k) => (k === i ? { ...l, name: n } : l)));
}
export async function removeList(i) {
  if (watch.lists.length <= 1) throw new Error("至少要留一組");
  await save(watch.lists.filter((_, k) => k !== i));
  pickList(Math.max(0, Math.min(watch.cur, watch.lists.length - 1)));
}

export const ym = (m) => (m ? `${Math.floor(m / 100)} 年 ${m % 100} 月` : "");
