// 產生 core.js：網站現在用的計算（frontend/src 的 fees、dates、holdings、fields、api）原封不動接在假後端前面，
// 三版畫面上的市值、賺賠、手續費和正式網站同一套算法。改了 mock.js 或 frontend/src 之後：node make-core.mjs
import { readFileSync, writeFileSync } from "node:fs";
const src = (f) => readFileSync(new URL(`../../frontend/src/${f}`, import.meta.url), "utf8");
const strip = (s) => s.replace(/^import .*$/gm, "").replace(/^export \{.*$/gm, "").replace(/^export /gm, "");
const cut = (s, from, to) => { const a = s.indexOf(from), b = to ? s.indexOf(to, a) : undefined; if (a < 0 || (to && b < 0)) throw new Error(`找不到 ${from}`); return s.slice(a, b); };
const names = "TODAY CLOSE_DAY STOCKS SCENES KIND_NAME settings load holdings holding byCode entries add addEntry match sell setStop remove editEntry delEntry trades undoSale pnlOffer setCapital preview search resolve codeLike "
  + "isUs sharesText sellCost missingReason stopHit gapsText closeDays signedMoney moneyIn leverageOf shortDay parseDay cleanNumber numberProblem money price pct sign FEE_RATE taxRate";
writeFileSync(new URL("core.js", import.meta.url), `// 自動產生（node make-core.mjs），不要直接改
window.HC = (() => {
"use strict";
${strip(src("fees.js"))}
const feeOf = fee;
${strip(src("dates.js"))}
${strip(src("holdings.js"))}
${strip(cut(src("fields.js"), "export const cleanNumber", "function cleanInput"))}
${strip(cut(src("api.js"), "export const pct"))}
${readFileSync(new URL("mock.js", import.meta.url), "utf8")}
load("normal");
return { ${names.split(" ").join(", ")},
  amounts: (h) => amounts(h, settings.fee_discount), totals: (list) => totals(list, settings.fee_discount) };
})();
`);
