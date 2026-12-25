// 「今天要做的事」的件數，市場首頁的今天卡和「我的」紅點共用（今天頁自己有資料，直接呼叫 site.js todayTodo）。
// 會打 API，判斷都在 site.js todayTodo（純函式，有測試）。讀不到的那一項就當沒有，不影響其他頁。
import { api, getToday, onFresh } from "./api.js";
import { holdingTodos } from "./look.js";
import { settingsKnown, settings } from "./settings.js";
import { planInfo, registerState, todayTodo } from "./site.js";

let forwardPromise = null;
onFresh(() => { forwardPromise = null; });
export function getForward(fresh = false) {
  if (fresh || !forwardPromise) forwardPromise = api.get("/forward").catch((e) => { forwardPromise = null; throw e; });
  return forwardPromise;
}

// 不知道持倉登記了沒（讀不到）就回傳 null，不說「今天沒有要你看的事」
export async function loadTodo() {
  const [t, h, f] = await Promise.allSettled([getToday(), api.get("/holdings"), getForward(), settingsKnown()]);
  if (settings.holdings_done !== true && (h.status !== "fulfilled" || !settings.known)) return null;
  if (h.status !== "fulfilled") return null; // 也不知道有沒有碰到停損價
  const d = t.status === "fulfilled" ? t.value : null;
  const registerKind = h.status === "fulfilled" ? registerState({ holdings: h.value, done: settings.holdings_done === true }) : null;
  return todayTodo({
    ready: !!(d?.ready || d?.us),
    registerKind,
    legacyNote: planInfo(settings.plan, d?.plan_names || {}, settings.plan_note).legacyNote,
    forwardNeeds: f.status === "fulfilled" ? f.value?.needs_user || 0 : 0,
    paused: !!d?.notice,
    stale: !!(d?.ready && d.stale),
    mine: holdingTodos(h.value),
  });
}
