// 隔日沖（紙上記錄）放進模擬帳戶頁的畫面資料（純函式，node --test 測）。資料從 /api/overnight，規則寫死在 docs/overnight.md。
// 它不是 /api/paper 的帳戶：選到它只換畫面，不存進 /paper 的設定。
export const ID = "overnight";
export const VOTE = "overnightVote"; // 投票版（docs/overnight-vote.md），/api/overnight-vote，欄位一樣、多一塊 versus
export const AI = "overnightAi"; // AI 版（docs/overnight-ai.md），/api/overnight-ai，每天多一塊 ai（理由、新聞），三版的比較在 three
export const IDS = [ID, VOTE, AI];

// 名稱後面的小標籤：一直看得出來它還沒證實會賺（12/27 第一次看的人把「還沒證實」讀成消息還沒證實，改測試中）
const TAG = { passed: "過關", failed: "沒過", stopped: "已停", unclear: "筆數不夠" };

// 狀態卡的那一列，欄位和 accountRows 的一樣：同樣的本金乘報酬；比 0050＝減掉同一天開始的 0050。讀不到就沒有這一列
export function overnightRow(o, capital, id = ID) {
  if (!o?.main) return null;
  const waiting = o.state === "waiting" || !o.start_on;
  const ret = waiting ? null : o.main.return ?? null, base = o.hold0050?.return;
  return { id, name: o.name || "隔日沖", tag: TAG[o.state] || "測試中", waiting, started_on: waiting ? null : o.start_on, return: ret,
    pnl: ret == null || !capital ? null : ret * capital, vs: ret == null || base == null ? null : ret - base, base: ret == null ? null : base ?? null };
}

// 放在 0050 基準的前面，跟其他策略排在一起
export function withOvernight(rows, row) {
  if (!row) return rows;
  const i = rows.findIndex((a) => a.benchmark);
  return i < 0 ? [...rows, row] : [...rows.slice(0, i), row, ...rows.slice(i)];
}

// 走勢線：同樣的本金從開始日畫起；少於兩天不畫。投票版多一條同一段日子的隔日沖，AI 版多兩版
export function overnightSeries(o, capital) {
  const line = (c) => (c || []).filter((p) => p.ret != null).map((p) => ({ time: p.date, value: capital * (1 + p.ret) }));
  const main = line(o?.main?.curve), hold = line(o?.hold0050?.curve), other = line((o?.versus || o?.three)?.main_curve), vote = line(o?.three?.vote_curve);
  if (main.length < 2) return [];
  return [...(hold.length > 1 ? [{ name: "0050", color: "--off", data: hold }] : []), ...(other.length > 1 ? [{ name: "隔日沖", color: "--warn", data: other }] : []), ...(vote.length > 1 ? [{ name: "投票版", color: "--third", data: vote }] : []), { name: o.name || "隔日沖", color: "--on", data: main }];
}

// AI 版那天為什麼這樣選：有存到決定就是它寫的那句，漏記就是沒存成的原因；另外兩版沒有
const whyOf = (r) => r.ai?.why || (r.status !== "held" && r.reason) || "";
// 問了幾次、幾次選這個
export const votesText = (r) => (r.ai.votes ? `問 ${r.ai.asks} 次，${r.ai.votes} 次${r.stock_id ? "選這檔" : "說不買"}` : `問 ${r.ai.asks} 次，每次都不一樣`);

// 一天一列（最新的在前）。沒有買賣的那幾天也列，text 說那天怎麼了；有買的 text 是空的、列買價賣價
export function overnightDays(rows, ai = false) {
  return (rows || []).map((r, i) => {
    const traded = r.buy != null && r.status !== "not_filled", forced = traded && r.sell_at === "forced";
    const next = rows[i - 1]?.date; // 下一個交易日：不是那天賣的才寫是哪天賣的
    return { ...r, traded, forced, late: !!(traded && !forced && r.sell != null && next && r.sell_date > next),
      why: ai ? whyOf(r) : "", text: traded ? "" : r.status === "today" ? "今天收盤買" : ai && r.status === "none" ? "不買" : { none: "沒有夠好的", not_filled: "鎖漲停，沒買到", held: "前一檔還沒賣掉，不買", missed: "那天沒跑，沒買" }[r.status] || r.reason || "—" };
  });
}

// 條件不同會差多少：第一列是現在這樣。用收盤資料挑的（close_info）實際做不到，數字又好看，不放上畫面，只留在資料庫
const IF = { slip2: "買賣價各再差 0.1%", full_fee: "手續費沒打折", at1324: "13:24 就買" };
export function compareRows(o) {
  const main = o?.main;
  return main?.avg_net == null ? [] : [{ id: "main", name: "現在這樣", avg_net: main.avg_net, return: main.return },
    ...(o.compare || []).filter((x) => IF[x.id]).map((x) => ({ ...x, name: IF[x.id] }))];
}

// 投票版和隔日沖比（AI 版是三版一起比）：只算每一版都有記到、都賣完的同一批交易日
export function versusRows(o) {
  const v = o?.versus, t = o?.three;
  if (t) return [{ id: "ai", name: "AI 版", ...t.ai }, { id: "vote", name: "投票版", ...t.vote }, { id: "main", name: "隔日沖", ...t.main }];
  return v ? [{ id: "vote", name: "投票版", ...v.vote }, { id: "main", name: "隔日沖", ...v.main }] : [];
}
// 有結論了才有字
export const versusText = (o) => o?.three ? { ai: "比完了：AI 版比隔日沖好。", main: "比完了：隔日沖比 AI 版好。", same: "比完了：AI 版和隔日沖分不出誰好。" }[o.three.state] || "" : ({ vote: "比完了：投票版比隔日沖好。", main: "比完了：隔日沖比投票版好。", same: "比完了：兩版分不出誰好。" })[o?.versus?.state] || "";
