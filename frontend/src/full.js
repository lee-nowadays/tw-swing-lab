// 使用者 12/28：「我只看我需要看的，一堆多餘的區塊」。他看的留在畫面上；Claude 看的（模擬實驗、回測、算法說明、
// 細的市場指標）平常不顯示、也不在選單裡，網址後面加 ?all=1 打開網站才會全部出現（分類寫在 docs/design-rules.md 第 5 節）。
// 會影響他真錢的（風險線、停損價、分割沒登記、資料過期）不放在這裡，一定看得到。
const asked = typeof location !== "undefined" && /[?&]all=1\b/.test(`${location.search}${location.hash}`);
export const full = { on: asked };
