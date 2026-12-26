// 「今天要做的事」的件數，市場首頁的今天卡和「我的」紅點共用（今天頁自己有資料，直接呼叫 site.js todayTodo）。
// 會打 API，判斷都在 site.js todayTodo（純函式，有測試）。讀不到的那一項就當沒有，不影響其他頁。
import { api, getToday, live, onFresh } from "./api.js";
import { holdingTodos } from "./look.js";
import { getMoney, noteDay } from "./moneystore.js";
import { settingsKnown, settings } from "./settings.js";
import { planInfo, registerState, todayTodo } from "./site.js";
import { warnings } from "./wealth.js";

let forwardPromise = null;
onFresh(() => { forwardPromise = null; });
export function getForward(fresh = false) {
  if (fresh || !forwardPromise) forwardPromise = api.get("/forward").catch((e) => { forwardPromise = null; throw e; });
  return forwardPromise;
}

// 後端在睡時持倉先用上次存的，金額沒有存在手機上：這時最多等 4 秒，不讓整張卡卡住（醒來後 api-fresh 會重算）
const soon = (p) => Promise.race([p, new Promise((ok) => setTimeout(() => { if (live.waking) ok(null); }, 4000))]);
// 超過你自己設的風險線、和 ETF 換檔規則不一樣（資產頁同一套）；今天頁也用這個
export const riskTodos = (holdings, data, today) => warnings({ holdings, data, target: today?.core?.target ?? today?.detail?.etf_target ?? null,
  date: today?.date, flip: !!today?.date && (today?.core?.switches_30d || []).at(-1)?.date === today.date });

// 不知道持倉登記了沒（讀不到）就回傳 null，不說「今天沒有要你看的事」
export async function loadTodo() {
  const [t, h, f, , m] = await Promise.allSettled([getToday(), api.get("/holdings"), getForward(), settingsKnown(), soon(getMoney())]);
  if (settings.holdings_done !== true && (h.status !== "fulfilled" || !settings.known)) return null;
  if (h.status !== "fulfilled") return null; // 也不知道有沒有碰到停損價
  const d = t.status === "fulfilled" ? t.value : null;
  if (m.status === "fulfilled") noteDay(h.value, m.value);
  const registerKind = h.status === "fulfilled" ? registerState({ holdings: h.value, done: settings.holdings_done === true }) : null;
  return todayTodo({
    ready: !!(d?.ready || d?.us),
    registerKind,
    legacyNote: planInfo(settings.plan, d?.plan_names || {}, settings.plan_note).legacyNote,
    forwardNeeds: f.status === "fulfilled" ? f.value?.needs_user || 0 : 0,
    paused: !!d?.notice,
    stale: !!(d?.ready && d.stale),
    riskUnread: !(m.status === "fulfilled" && m.value),
    mine: [...holdingTodos(h.value), ...riskTodos(h.value, m.status === "fulfilled" ? m.value : null, d)],
  });
}
