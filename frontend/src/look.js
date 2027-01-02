// 你的持倉裡要看一下的事：分割、減資還沒登記的，和收盤碰到自己設的停損價的（今天頁、持倉頁、市場首頁的今天卡、「我的」紅點共用）。
// 只寫發生什麼事，不叫人買賣。h.split 是後端比對出來的（web/splits.py），網站不會自己改持倉。
import { price } from "./api.js";
import { shortDay } from "./dates.js";
import { isUs, stopHit } from "./holdings.js";

const NAME = { split: "股票分割", capital_reduction: "減資", reference: "股數變動" };
const splitName = (s) => NAME[s.up ? "split" : s.kind];

// 例如「在 6/18 一股變四股，你還沒登記，所以看起來像大賠」。變成幾股算不準的就說算不準，不猜
export function splitText(h) {
  const s = h.split, day = shortDay(s.date), known = h.cost != null && h.close != null;
  const why = s.up || s.down
    ? `${day} ${s.up ? `1 股分割為 ${s.up} 股` : `${s.down} 股合併為 1 股`}，尚未新增，${
      known && s.up && h.close < h.cost ? "目前損益會顯示大幅虧損" : known && s.down && h.close > h.cost ? "目前損益會顯示大幅獲利" : "股數與市值尚未調整"}${
      s.up && s.sale ? `；${shortDay(s.sale)} 的賣出是在新增股票分割之前記的，請先刪除那筆賣出` : s.sold ? "；之後還有賣出，算不出剩下幾股" : s.down ? "；不足 1 股的會換成現金，算不出剩下幾股" : ""}`
    : s.kind === "reference" ? `${day} 參考價調整（${price(s.before)} → ${price(s.after)}），可能為${s.after < s.before ? "股票股利或分割" : "減資或反分割"}，尚未新增，算不出股數`
      : `${day} ${s.kind === "split" ? "股票分割，比例不是整數" : "減資，可能退還現金"}，尚未新增，算不出股數`;
  return `${why}${h.stop > 0 ? `。停損價 ${price(h.stop)} 如果是調整前的價位，請一起修改` : ""}`;
}
export const splitAct = (h) => (h.split.shares ? "新增股票分割" : "調整股數");
// 清單每一列下面的一句
export const splitShort = (h) => `${shortDay(h.split.date)} 的${splitName(h.split)}尚未新增，損益不正確`;
// 打開「記一筆」時，表單上面的一句
export function splitNote(h) {
  const s = h.split;
  // 照這樣存不進去（web/split_order.py），先說清楚要做什麼
  if (s.up && s.sale) return `${shortDay(s.sale)} 的賣出是在新增股票分割之前記的，損益是用分割前的均價算的。請先到「交易紀錄」的「賣出」刪除那筆，新增股票分割後，再重新新增賣出。`;
  const how = s.shares ? `已依 1 股分割為 ${s.up} 股試算，請和券商的股數核對後再儲存。`
    : `請輸入券商目前的股數與均價。${s.after > s.before ? `${splitName(s)}減少的股數不是賣出，問你是否已賣出時，請選「原本股數有誤」。` : ""}`;
  return `${how}${h.stop > 0 ? `停損價 ${price(h.stop)} 不會自動調整，新增後請自己修改。` : ""}`;
}

// 今天頁「要你看的事」裡跟持倉有關的幾行，點了到那一檔。us＝美股的，列在美股那一邊的今天頁
export function holdingTodos(rows) {
  const who = (h) => `${h.stock_id} ${h.name || ""}`.trim();
  return (rows || []).flatMap((h) => [
    ...(h.split ? [{ key: `split${h.id}`, to: `/holdings?split=${h.id}`, text: `${who(h)} ${splitText(h)}`, act: splitAct(h) }] : []),
    ...(stopHit(h) ? [{ key: `stop${h.id}`, to: `/holdings?see=${h.id}`,
      text: `${who(h)} 已達停損價 ${price(h.stop)}（${h.close_date ? `${shortDay(h.close_date)} ` : ""}收盤價\u00a0${price(h.close)}）` }] : []),
  ].map((x) => (isUs(h.stock_id) ? { ...x, us: true } : x)));
}
