// 手續費、證交稅只寫在這裡（12/23 審查：抄在好幾個檔案，已經開始不一致）。後端在 src/twswing/sim/engine.py 的 Costs。
export const FEE_RATE = 0.001425; // 券商手續費上限，實際看折扣
export const MIN_FEE_LOT = 20; // 整股最低
export const MIN_FEE_ODD = 1; // 零股多數券商最低 1 元
export const taxRate = (stockId) => (String(stockId).startsWith("00") ? 0.001 : 0.003); // ETF 0.1%、股票 0.3%
// 一筆手續費（券商無條件捨去到元）
export const fee = (gross, shares, discount) => Math.max(shares >= 1000 ? MIN_FEE_LOT : MIN_FEE_ODD, Math.floor(gross * FEE_RATE * (discount || 1)));
// 賣出的證交稅（無條件捨去到元）
export const sellTax = (gross, stockId) => Math.floor(gross * taxRate(stockId));
