// 你的持倉裡要看一下的事：分割、減資還沒登記的，和收盤碰到自己設的停損價的（今天頁、持倉頁、市場首頁的今天卡、「我的」紅點共用）。
// 只寫發生什麼事，不叫人買賣。h.split 是後端比對出來的（web/splits.py），網站不會自己改持倉。
import { price } from "./api.js";
import { shortDay } from "./dates.js";
import { isUs, stopHit } from "./holdings.js";

const CN = ["", "一", "兩", "三", "四", "五", "六", "七", "八", "九", "十"];
const cn = (n) => CN[n] || ` ${n} `;
const NAME = { split: "分割", capital_reduction: "減資", reference: "股數變動" };
const splitName = (s) => NAME[s.up ? "split" : s.kind];

// 例如「在 6/18 一股變四股，你還沒登記，所以看起來像大賠」。變成幾股算不準的就說算不準，不猜
export function splitText(h) {
  const s = h.split, day = shortDay(s.date), known = h.cost != null && h.close != null;
  const why = s.up || s.down
    ? `在 ${day} ${s.up ? `一股變${cn(s.up)}股` : `${cn(s.down).trimStart()}股併成一股`}，你還沒登記，所以${
      known && s.up && h.close < h.cost ? "看起來像大賠" : known && s.down && h.close > h.cost ? "看起來像大賺" : "股數和市值還是舊的"}${
      s.up && s.sale ? `；${shortDay(s.sale)} 的賣出比分割先記了，要先刪掉那筆` : s.sold ? "；之後又賣過，剩幾股這裡算不準" : s.down ? "；零頭會換成現金，剩幾股這裡算不準" : ""}`
    : s.kind === "reference" ? `在 ${day} 股價重新算過（${price(s.before)} → ${price(s.after)}），可能是${s.after < s.before ? "配股或分割" : "減資或併股"}，你還沒登記；變成幾股這裡算不準`
      : `在 ${day} ${s.kind === "split" ? "分割，比例不是整數" : "減資，可能有退現金"}，你還沒登記；變成幾股這裡算不準`;
  return `${why}${h.stop > 0 ? `。你設的停損價 ${price(h.stop)} 如果是之前的價位，也要改` : ""}`;
}
export const splitAct = (h) => (h.split.shares ? "記分割" : "照券商改");
// 清單每一列下面的一句
export const splitShort = (h) => `${shortDay(h.split.date)} 的${splitName(h.split)}還沒登記，這裡的賺賠不準`;
// 打開「記一筆」時，表單上面的一句
export function splitNote(h) {
  const s = h.split;
  // 照這樣存不進去（web/split_order.py），先說清楚要做什麼
  if (s.up && s.sale) return `${shortDay(s.sale)} 的賣出比分割先記了，賺賠是用分割前的均價算的。先到賣出紀錄刪掉那筆，回來記分割，再記賣出。`;
  const how = s.shares ? `照一股變${cn(s.up)}股先幫你算好了，和券商的股數對一下再存。`
    : `照券商現在的股數和均價填。${s.after > s.before ? `${splitName(s)}少掉的不是賣掉，問到時選「原本登記錯」。` : ""}`;
  return `${how}${h.stop > 0 ? `停損價 ${price(h.stop)} 不會自動改，記好之後要自己改。` : ""}`;
}

// 今天頁「要你看的事」裡跟持倉有關的幾行，點了到那一檔。us＝美股的，列在美股那一邊的今天頁
export function holdingTodos(rows) {
  const who = (h) => `${h.stock_id} ${h.name || ""}`.trim();
  return (rows || []).flatMap((h) => [
    ...(h.split ? [{ key: `split${h.id}`, to: `/holdings?split=${h.id}`, text: `${who(h)} ${splitText(h)}`, act: splitAct(h) }] : []),
    ...(stopHit(h) ? [{ key: `stop${h.id}`, to: `/holdings?see=${h.id}`,
      text: `${who(h)} 已到你設的停損價 ${price(h.stop)}（${h.close_date ? `${shortDay(h.close_date)} ` : ""}收盤\u00a0${price(h.close)}）` }] : []),
  ].map((x) => (isUs(h.stock_id) ? { ...x, us: true } : x)));
}
