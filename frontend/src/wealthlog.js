// 淨資產的變化：每次打開網站記一筆當天的總數（後端一天只留最後一筆）。純函式，不碰畫面、不連網站。
import { closeParts, moneyIn, signedIn } from "./holdings.js";
import { shortDay } from "./dates.js";
import { missingText } from "./wealth.js";

const DAY = 864e5, iso = (t) => new Date(t).toISOString().slice(0, 10);
export const netOf = (x) => x.tw + x.us + x.cash - x.debt;

// 今天要記的那一筆。數字不完整就不記，why 說為什麼：少一檔股票、或賣了股票現金還沒改，圖上會變成假的大跌
// late：股價停在比較早那天的（lateText）；拿舊價格當今天的，圖會平一段、補好那天突然跳一大段
export function dayRow(w, d, today, late = "") {
  if (!w.filled) return { why: "填寫現金和信貸後才會開始記錄" };
  const miss = missingText(w);
  if (miss) return { why: `今天的淨資產先不記錄：${miss}` };
  if (d.unsettled) return { why: `今天的淨資產先不記錄：${shortDay(d.unsettled.day)} 有買賣，請先確認現金餘額已更新` };
  if (late) return { why: `${late}，今天的淨資產先不記錄` };
  const r = Math.round;
  return { row: { tw: r(w.tw), us: r(w.us), cash: r(w.cash), debt: r(w.debt), exposure: r(w.exposure) } };
}

export function lateText(holdings, today) {
  const old = closeParts(holdings, today).filter((x) => x.old).map((x) => x.text.split(" "));
  return old.map((t) => `${t.length > 1 ? t[0] : ""}收盤價只更新到 ${t.at(-1)}`).join("、");
}

// 畫圖用：第一筆到最後一筆的每一天都排出來，沒記的那天是 null（間隔才會照真的天數）
export function series(days) {
  if (!days.length) return { dates: [], v: [], rows: [] };
  const by = new Map(days.map((x) => [x.day, x])), dates = [];
  for (let t = Date.parse(days[0].day), end = Date.parse(days.at(-1).day); t <= end; t += DAY) dates.push(iso(t));
  const rows = dates.map((k) => by.get(k) || null);
  return { dates, rows, v: rows.map((x) => (x ? netOf(x) : null)) };
}

// 最新一筆跟大約一個月前比（還沒記滿一個月就跟第一筆比）；分成股票、現金、信貸各差多少
export function changeText(days, today = days.at(-1)?.day) {
  if (days.length < 2) return null;
  const now = days.at(-1), far = iso(Date.parse(now.day) - 30 * DAY);
  const was = [...days].reverse().find((x) => x.day <= far) || days[0], net = netOf(now) - netOf(was);
  const stock = now.tw + now.us - was.tw - was.us, cash = now.cash - was.cash, debt = now.debt - was.debt;
  const bits = [stock && `股票 ${signedIn(stock)}`, cash && `現金 ${signedIn(cash)}`, debt && `信貸 ${signedIn(debt)}`].filter(Boolean);
  const last = now.day === today ? "" : `${shortDay(now.day)} `; // 今天沒記到：說是哪一天的
  return { net, head: last + (net ? `比 ${shortDay(was.day)} ${net > 0 ? "增加" : "減少"} ${moneyIn(Math.abs(net))}` : `和 ${shortDay(was.day)} 一樣`), parts: bits.join("、") };
}
