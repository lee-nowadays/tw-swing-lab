// 點進欄位就全選，直接打新的蓋掉舊的。等滑鼠把游標放好之後再選，不然會被取消（36.88 後面接著打 36.9 會變成 36.8836.9）
export const selectAll = (e) => {
  const el = e?.target;
  if (el?.select) setTimeout(() => { if (document.activeElement === el) el.select(); }, 0);
};
