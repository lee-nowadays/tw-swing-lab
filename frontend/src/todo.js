// 「今天要做的事」的件數，市場首頁的今天卡和「我的」紅點共用（今天頁自己有資料，直接呼叫 site.js todayTodo）。
// 會打 API，判斷都在 site.js todayTodo（純函式，有測試）。讀不到的那一項就當沒有，不影響其他頁。
import { api, getToday, onFresh } from "./api.js";
import { loadSettings, settings } from "./settings.js";
import { planInfo, registerState, todayTodo } from "./site.js";

let forwardPromise = null;
onFresh(() => { forwardPromise = null; });
export function getForward(fresh = false) {
  if (fresh || !forwardPromise) forwardPromise = api.get("/forward").catch((e) => { forwardPromise = null; throw e; });
  return forwardPromise;
}

export async function loadTodo() {
  const [t, h, f] = await Promise.allSettled([getToday(), api.get("/holdings"), getForward(), loadSettings()]);
  const d = t.status === "fulfilled" ? t.value : null;
  // 讀不到持倉時不能當成「沒登記」，那一項先不算
  const registerKind = h.status === "fulfilled" ? registerState({ holdings: h.value, done: settings.holdings_done === true }) : null;
  return todayTodo({
    ready: !!(d?.ready || d?.us),
    registerKind,
    legacyNote: planInfo(settings.plan, d?.plan_names || {}, settings.plan_note).legacyNote,
    forwardNeeds: f.status === "fulfilled" ? f.value?.needs_user || 0 : 0,
    paused: !!d?.notice,
    stale: !!(d?.ready && d.stale),
  });
}
