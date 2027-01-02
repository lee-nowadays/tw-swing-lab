// 隔日沖（紙上記錄）那一頁的畫面資料（純函式，node --test 測）。資料從 /api/overnight，規則寫死在 docs/overnight.md。
import { addDays } from "./when.js";
export const ID = "overnight";
export const VOTE = "overnightVote"; // 投票版（docs/overnight-vote.md），/api/overnight-vote，欄位一樣、多一塊 versus
export const AI = "overnightAi"; // AI 版（docs/overnight-ai.md），/api/overnight-ai，每天多一塊 ai（理由、新聞），三版的比較在 three

// 名稱後面的小標籤：一直看得出來它還沒證實會賺（12/27 第一次看的人把「還沒證實」讀成消息還沒證實，改測試中）
const TAG = { passed: "通過", failed: "未通過", stopped: "已停止", unclear: "筆數不足" };

// 後端的原版只叫「隔日沖」：畫面上三版放在一起，寫清楚是原版
const fullName = (o) => (!o.name || o.name === "隔日沖" ? "隔日沖原版" : o.name);

// 一版的累計：同樣的本金乘報酬；比 0050＝減掉同一天開始的 0050。讀不到就沒有
export function overnightRow(o, capital, id = ID) {
  if (!o?.main) return null;
  const waiting = o.state === "waiting" || !o.start_on;
  const ret = waiting ? null : o.main.return ?? null, base = o.hold0050?.return;
  return { id, name: fullName(o), tag: TAG[o.state] || "測試中", waiting, started_on: waiting ? null : o.start_on, return: ret,
    pnl: ret == null || !capital ? null : ret * capital, vs: ret == null || base == null ? null : ret - base, base: waiting ? null : base ?? null };
}

// 走勢線（%）：從開始日畫起，跟圖上面那排數字同一種寫法；少於兩天不畫。投票版多一條同一段日子的隔日沖，AI 版多兩版
export function overnightSeries(o) {
  const line = (c) => (c || []).filter((p) => p.ret != null).map((p) => ({ time: p.date, value: p.ret * 100 }));
  const main = line(o?.main?.curve), hold = line(o?.hold0050?.curve), other = line((o?.versus || o?.three)?.main_curve), vote = line(o?.three?.vote_curve);
  if (main.length < 2) return [];
  return [...(hold.length > 1 ? [{ name: "0050", color: "--off", data: hold }] : []), ...(other.length > 1 ? [{ name: "原版", color: "--warn", data: other }] : []), ...(vote.length > 1 ? [{ name: "投票版", color: "--third", data: vote }] : []), { name: fullName(o), color: "--on", data: main }];
}

// AI 自己寫的理由存起來就不改；裡面台灣人不會講的字，顯示的時候換掉（docs/words.md）
export const plainAi = (t) => (t || "").replace(/賺賠(?=不?划算)/g, "").replace(/賺賠/g, "損益"); // 正詞表：可以（把紀錄裡的舊字換掉）

// AI 版那天為什麼這樣選：有存到決定就是它寫的那句，漏記就是沒存成的原因；另外兩版沒有
const whyOf = (r) => plainAi(r.ai?.why) || (r.status !== "held" && r.reason) || "";
// 問了幾次、幾次選這個
export const votesText = (r) => (r.ai.votes ? `AI 判斷 ${r.ai.asks} 次，${r.ai.votes} 次${r.stock_id ? "選這檔" : "選擇不進場"}` : `AI 判斷 ${r.ai.asks} 次，結果都不同`);

// 一天一列（最新的在前）。沒有買賣的那幾天也列，text 說那天怎麼了；有買的 text 是空的、列買價賣價
export function overnightDays(rows, ai = false) {
  return (rows || []).map((r, i) => {
    const traded = r.buy != null && r.status !== "not_filled", forced = traded && r.sell_at === "forced";
    const next = rows[i - 1]?.date; // 下一個交易日：不是那天賣的才寫是哪天賣的
    return { ...r, traded, forced, late: !!(traded && !forced && r.sell != null && next && r.sell_date > next),
      why: ai ? whyOf(r) : "", text: traded ? "" : r.status === "today" ? "預計收盤買進" : ai && r.status === "none" ? "不進場" : { none: "沒有符合條件的股票", not_filled: "鎖漲停，未成交", held: "前一檔尚未賣出，不進場", missed: "計算失敗，未買進" }[r.status] || r.reason || "—" };
  });
}

// 條件不同會差多少：第一列是現在這樣。用收盤資料挑的（close_info）實際做不到，數字又好看，不放上畫面，只留在資料庫
const IF = { slip2: "買賣滑價各多 0.1%", full_fee: "手續費沒有折扣", at1324: "13:24 買進" };
export function compareRows(o) {
  const main = o?.main;
  return main?.avg_net == null ? [] : [{ id: "main", name: "目前條件", avg_net: main.avg_net, return: main.return },
    ...(o.compare || []).filter((x) => IF[x.id]).map((x) => ({ ...x, name: IF[x.id] }))];
}

// 投票版和隔日沖比（AI 版是三版一起比）：只算每一版都有記到、都賣完的同一批交易日
export function versusRows(o) {
  const v = o?.versus, t = o?.three;
  if (t) return [{ id: "ai", name: "AI 版", ...t.ai }, { id: "vote", name: "投票版", ...t.vote }, { id: "main", name: "原版", ...t.main }];
  return v ? [{ id: "vote", name: "投票版", ...v.vote }, { id: "main", name: "原版", ...v.main }] : [];
}
// 有結論了才有字
export const versusText = (o) => o?.three ? { ai: "比較結果：AI 版優於原版。", main: "比較結果：原版優於 AI 版。", same: "比較結果：AI 版和原版差不多。" }[o.three.state] || "" : ({ vote: "比較結果：投票版優於原版。", main: "比較結果：原版優於投票版。", same: "比較結果：兩版差不多。" })[o?.versus?.state] || "";

// ---------- 「隔日沖」那一頁：一天一張，三版排在一起（使用者 12/31：文字回報「有點不清楚」） ----------
// 四種「沒有數字」要分得出來：還沒更新（晚上才記）、賣不掉（還抱著）、不買（自己決定的）、沒跑成（沒買，之後不補，資料庫裡叫漏記）。
// 12/31 找人第一次看：「還沒記到」「漏記」會搞混，漏記又像買了忘了寫，所以改成這樣。
// 使用者 12/31 看圖：「為什麼又一堆小標」→ 每天一樣的理由、上面已經說過的原因都不寫，灰色小字只剩 AI 版那天自己寫的理由。
export const VERSIONS = [[ID, "原版"], [VOTE, "投票版"], [AI, "AI 版"]];
const NOT_YET = { kind: "wait", text: "尚未更新" }, MISSED = { kind: "missed", text: "計算失敗，未買進" };
const MAX_ROWS = 120; // 後端一版最多給幾天（overnight.py）
const md = (s) => (s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : "—");
const idle = (o, day) => (!o ? "載入失敗" : o.state === "waiting" || !o.start_on || day < o.start_on ? "尚未開始" : "");
const at = (o, day) => o.rows.find((r) => r.date === day);
// AI 版中午就先有今天的決定，晚上才記帳：資料日還沒到那天的，不算記好了
const booked = (o, day) => !!o.data_date && o.data_date >= day;
const isOpen = (d, holidays) => ![0, 6].includes(new Date(`${d}T00:00:00Z`).getUTCDay()) && !holidays.includes(d);
export function stepDay(d, n, holidays) { do d = addDays(d, n); while (!isOpen(d, holidays)); return d; }
const clock = (now) => new Date(now + 8 * 3600_000).toISOString();
// 過了下一個交易日 09:00 還沒記的不再補（docs/overnight.md）
export const tooLate = (day, now, holidays) => clock(now).slice(0, 16) >= `${stepDay(day, 1, holidays)}T09:00`;

// 有東西可以看的日子（舊到新）。滿 120 天的那版，最舊那天的前一筆已經看不到，不列；最新記好的那天
export function boardDays(os) {
  const from = os.filter((o) => (o?.rows || []).length >= MAX_ROWS).map((o) => o.rows.at(-1).date).sort().at(-1) || "";
  return [...new Set(os.flatMap((o) => (o?.rows || []).flatMap((r) => [r.date, r.sell_date])).filter((d) => d && d > from))].sort();
}
export const lastBooked = (os) => os.map((o) => o?.data_date).filter(Boolean).sort().at(-1) || null;

// 那天早上賣的：kind sold 才有賣價和賺賠，其他的看 text。prev＝上一個交易日
export function soldOn(o, day, prev, id = ID) {
  const off = idle(o, day);
  if (off) return { kind: "off", text: off };
  const s = o.rows.find((r) => r.sell_date === day);
  if (s) return { kind: "sold", stock_id: s.stock_id, name: s.name, buy: s.buy, sell: s.sell, net: s.net,
    note: [s.date < prev ? `${md(s.date)} 買進` : "", { close: "開盤未成交，收盤賣出", forced: "賣不掉，以 9 折計價" }[s.sell_at] || ""].filter(Boolean).join("，") };
  const r = at(o, day), stopped = o.state === "stopped";
  const held = o.rows.find((x) => x.status === "bought" && x.date < day && (!x.sell_date || x.sell_date > day));
  if (held) {
    const h = { stock_id: held.stock_id, name: held.name, buy: held.buy };
    if (!booked(o, day) && !stopped) return { ...h, kind: "wait", text: "尚未更新" };
    // 那天沒跑成，賣掉了沒要等之後補（AI 版等資料收齊才記，不會這樣）
    return { ...h, kind: "held", text: r?.status === "missed" && !held.sell_date && id !== AI ? "賣出結果還沒確認" : "賣不掉，繼續持有" };
  }
  if (stopped && !r) return { kind: "off", text: "已停止" };
  // 前一天的還沒記到，就不知道今天有沒有東西要賣
  if (!booked(o, day) && prev >= o.start_on && !at(o, prev)) return NOT_YET;
  return { kind: "none", text: "沒有賣出" };
}

// 那天下午買的：買了哪檔、不買、沒買到、沒跑成。why 只有 AI 版有（它那天寫的）。late＝過了期限（tooLate）
export function boughtOn(o, day, id, late = false) {
  const off = idle(o, day);
  if (off) return { kind: "off", text: off };
  const r = at(o, day), ai = id === AI;
  if (!r) return o.state === "stopped" ? { kind: "off", text: "已停止" } : late && !ai ? MISSED : NOT_YET; // AI 版中午存過的，晚幾天還會補記
  const x = { stock_id: r.stock_id, name: r.name, buy: r.buy, flag: r.flag || "" };
  if (r.status === "bought") return { ...x, kind: "buy", why: ai ? whyOf(r) : "" };
  if (r.status === "today") return { ...x, kind: "today", text: "預計買進", why: whyOf(r) };
  if (r.status === "not_filled") return { ...x, buy: null, kind: "none", text: "未成交" };
  if (r.status === "none" || r.status === "held") return { kind: "none", text: "不進場", why: ai && r.status === "none" ? whyOf(r) : "" };
  return MISSED;
}

// 累計走勢（%）：三版和 0050 畫在同一張，到 day 為止；少於兩天不畫。原版和投票版常常買同一檔、線疊在一起，所以投票版畫虛線
// 三個顏色在卡片底色上色盲也分得開（量過），也避開漲跌的紅綠
export const INK = { [ID]: "#3987e5", [VOTE]: "#c98500", [AI]: "#d64f9a", base: "#9ba1ab" };
export function boardSeries(list, day) {
  const line = (c) => (c || []).filter((p) => p.date <= day && p.ret != null).map((p) => ({ time: p.date, value: p.ret * 100 }));
  const base = list.map((x) => x.o).filter(Boolean).sort((a, b) => ((a.start_on || "9") < (b.start_on || "9") ? -1 : 1))[0]; // 0050 從最早開始的那版算起
  return [{ name: "0050", color: INK.base, data: line(base?.hold0050?.curve) }, ...list.map(({ id, name, o }) => ({ name, color: INK[id], dashed: id === VOTE, data: line(o?.main?.curve) }))].filter((x) => x.data.length > 1);
}

// 圖左邊的刻度：+2.5%、0%、−5%
export const axisPct = (v) => `${v > 0 ? "+" : ""}${String(+v.toFixed(2)).replace("-", "−")}%`;

// 累計到那天：賺賠、同一段日子的 0050。day 用最新記好的那天為止
export function totalOn(o, day) {
  const off = idle(o, day);
  if (off) return { text: off, sold: null, ret: null, base: null };
  const on = (c) => (c || []).filter((p) => p.date <= day).at(-1)?.ret ?? null;
  const sold = (o.main.closed || 0) - o.rows.filter((r) => r.sell_date > day).length;
  return { text: sold ? "" : "還沒有賣出", sold, ret: sold ? (day >= o.data_date ? o.main.return : on(o.main.curve)) : null, base: on(o.hold0050?.curve), since: o.start_on, tag: TAG[o.state] || "" };
}

// 0050 一列；哪一版從別天重新開始，就照開始日各一列
export function baseRows(totals) {
  const by = new Map(totals.filter((t) => t.since && t.base != null).map((t) => [t.since, t.base]));
  return [...by].map(([since, ret]) => ({ since, ret, name: by.size > 1 ? `0050（${md(since)} 起）` : "0050" }));
}

// 應該有的那天還沒有：記帳是台灣時間 19:50 到 22:20，沒記到的半夜和隔天早上還會再試（overnight.yml），隔天 09:00 過了就不補
export function waitingText(os, now, holidays) {
  const today = clock(now).slice(0, 10), hm = clock(now).slice(11, 16), open = isOpen(today, holidays);
  const lack = (d) => { const on = os.filter((o) => o && o.state !== "stopped" && o.start_on && o.start_on <= d); return on.filter((o) => !(booked(o, d) && at(o, d) && at(o, d).status !== "today")).length / (on.length || 1); };
  const early = open && hm < "19:50", day = open && !early ? today : stepDay(today, -1, holidays), n = lack(day); // day：現在應該記好的那天
  const what = `${md(day)} ${n < 1 ? "部分尚未更新" : "尚未更新"}`;
  if (n && day === today && hm <= "22:20") return { text: `${what}，預計 22:20 前更新`, warn: false };
  if (n && !tooLate(day, now, holidays)) return { text: `${what}，${md(stepDay(day, 1, holidays))} 09:00 前會再次更新`, warn: true };
  if (n === 1) return { text: `${md(day)} 更新失敗`, warn: true };
  return early && lack(today) ? { text: `${md(today)} 預計 19:50 後更新`, warn: false } : null;
}
