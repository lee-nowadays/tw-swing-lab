// 選股表、自選股：幾個頁面共用，載入一次就好
import { reactive } from "vue";
import { api } from "../../api.js";

let screenerPromise = null;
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

// 自選股：存在網站上，換手機、電腦都看得到
export const watch = reactive({ ids: [], loaded: false });
let watchPromise = null;
export function loadWatch() {
  if (!watchPromise) {
    watchPromise = api.get("/watchlist").then((w) => { watch.ids = w.ids; watch.loaded = true; })
      .catch((e) => { watchPromise = null; throw e; });
  }
  return watchPromise;
}
export async function toggleWatch(id) {
  const before = watch.ids.slice();
  watch.ids = watch.ids.includes(id) ? watch.ids.filter((x) => x !== id) : [...watch.ids, id];
  try { watch.ids = (await api.put("/watchlist", { ids: watch.ids })).ids; }
  catch (e) { watch.ids = before; throw e; }
}

export const ym = (m) => (m ? `${Math.floor(m / 100)} 年 ${m % 100} 月` : "");
