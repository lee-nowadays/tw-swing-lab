// 選股表、自選股：幾個頁面共用，載入一次就好
import { reactive } from "vue";
import { api, onFresh } from "../../api.js";
import { isUs } from "../../holdings.js";
import { market } from "../../market.js";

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

// 美股選股表：欄位和台股那張一樣的意思，另外存一份
let usPromise = null, usAt = 0;
onFresh(() => { usPromise = null; });
export function getUsScreener() {
  if (!usPromise || Date.now() - usAt > 30 * 60 * 1000) {
    usAt = Date.now();
    usPromise = api.get("/us/screener").then((s) => {
      const rows = s.data.map((v) => Object.fromEntries(s.cols.map((k, i) => [k, v[i]])));
      return { date: s.date, fresh: s.fresh, rows, byId: new Map(rows.map((r) => [r.id, r])) };
    }).catch((e) => { usPromise = null; throw e; });
  }
  return usPromise;
}

// 自選股：存在網站上，換手機、電腦都看得到；可以分好幾組（使用者 12/22）
// watch.ids＝現在選的那一組（☆ 加進、移出的也是這一組）；選哪一組記在這台裝置
export const watch = reactive({
  lists: [], cur: 0, loaded: false, failed: false, // failed＝讀不到（跟「還沒有自選股」分開說）
  get ids() { return this.lists[this.cur]?.ids || []; },
  get name() { return this.lists[this.cur]?.name || ""; },
});
// 同一組裡台股、美股都可以放；畫面只列現在看的那一邊
export const hereIds = (ids = watch.ids) => ids.filter((x) => isUs(x) === market.us);
let watchPromise = null;
onFresh(() => { watchPromise = null; });
const CUR_KEY = "watch_cur";
let server = []; // 最後一次從網站讀到的
function setLists(lists) {
  const same = watch.name ? lists.findIndex((l) => l.name === watch.name) : -1; // 別台裝置加減組之後，還是停在同一組
  const saved = Number(localStorage.getItem(CUR_KEY) || 0);
  watch.lists = lists;
  watch.cur = same >= 0 ? same : Math.min(Math.max(0, watch.cur || saved), lists.length - 1);
}
// 讀和存都排隊一個一個來：慢回來的舊清單才不會蓋掉剛存好的
let queue = Promise.resolve();
let waiting = 0; // 還沒存完的有幾個；存完之前畫面照改好的樣子顯示
const enqueue = (fn) => { const p = queue.then(fn); queue = p.catch(() => {}); return p; };
async function read(get = api.get) {
  server = (await get("/watchlists")).lists;
  if (!watch.loaded || !waiting) setLists(server);
  watch.loaded = true;
  watch.failed = false;
}
export function loadWatch() {
  if (!watchPromise) {
    watchPromise = enqueue(read).catch((e) => { watchPromise = null; watch.failed = true; throw e; });
  }
  return watchPromise;
}
let picks = 0; // 換過幾次組
export function pickList(i) {
  picks += 1;
  watch.cur = i;
  try { localStorage.setItem(CUR_KEY, String(i)); } catch { /* 略過 */ }
}
// 存之前先重讀，再把「這次的改動」套上去：畫面上的清單可能是舊的，整包蓋回去會把別台裝置加的弄丟。
// change(清單) → 新清單
function save(change) {
  if (watch.loaded) watch.lists = change(watch.lists);
  waiting += 1;
  return enqueue(async () => {
    try {
      await read(api.getNow); // 一定要網站上現在的：拿到這台存過的舊清單會蓋掉別台加的
      server = (await api.put("/watchlists", { lists: change(server) })).lists;
    } finally {
      waiting -= 1;
      if (!waiting && watch.loaded) setLists(server);
    }
  });
}
// 改某一組：用組名找，不用第幾個（別台裝置可能加減過組）
const edit = (name, fn) => (lists) => {
  if (name && !lists.some((l) => l.name === name)) throw new Error(`「${name}」群組已在其他裝置修改或刪除`);
  return lists.flatMap((l, i) => ((name ? l.name === name : i === watch.cur) ? fn(l) : [l]));
};
// 上限跟後端一樣（api.py WatchGroupIn、WatchlistsIn）：後端擋的那句是英文，這裡先擋
const MAX_IDS = 200, MAX_LISTS = 20;
export async function toggleWatch(id) {
  const add = !watch.ids.includes(id); // 照使用者看到的 ☆／★ 決定加還是拿掉
  await save(edit(watch.name, (l) => {
    const ids = l.ids.filter((x) => x !== id);
    if (add && ids.length >= MAX_IDS) throw new Error(`每個群組最多 ${MAX_IDS} 檔`);
    return [{ ...l, ids: [...ids, ...(add ? [id] : [])] }];
  }));
}
// 這檔在哪幾組
export async function addList(name) {
  const n = String(name || "").trim();
  if (!n) return;
  await save((lists) => {
    if (lists.some((l) => l.name === n)) throw new Error("群組名稱不可重複");
    if (lists.length >= MAX_LISTS) throw new Error(`最多 ${MAX_LISTS} 個群組`);
    return [...lists, { name: n, ids: [] }];
  });
  pickList(watch.lists.findIndex((l) => l.name === n));
}
export async function renameList(i, name) {
  const n = String(name || "").trim(), old = watch.lists[i].name;
  await save((lists) => {
    if (!n) throw new Error("群組名稱不可空白");
    if (lists.some((l) => l.name !== old && l.name === n)) throw new Error("群組名稱不可重複");
    return edit(old, (l) => [{ ...l, name: n }])(lists);
  });
}
export async function removeList(i) {
  const old = watch.lists[i].name, before = picks;
  try {
    await save((lists) => {
      if (lists.length <= 1) throw new Error("至少要保留一個群組");
      return edit(old, () => [])(lists);
    });
  } catch (e) {
    // 沒刪成：畫面已經先跳到下一組了，回到原來那一組，不然再按一次會刪到別組。這中間自己換了組就照他選的
    const back = watch.lists.findIndex((l) => l.name === old);
    if (picks === before && back >= 0) watch.cur = back;
    throw e;
  }
  pickList(Math.max(0, Math.min(watch.cur, watch.lists.length - 1)));
}

export const ym = (m) => (m ? `${Math.floor(m / 100)} 年 ${m % 100} 月` : "");
