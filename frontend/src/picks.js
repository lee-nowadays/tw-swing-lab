// 今天頁的個股候選照型態的狀態分開（狀態四種：實際下單／模擬實驗／基準／移除，後端照 status.py 算好放在
// /api/today 的 patterns 裡，這裡不寫死型態名稱）：
// - live（實際下單）的候選：才做成買進卡片（股數、「我買了」）。
// - paper（模擬實驗）的候選：只列在「模擬帳戶今天照跑的訊號」，不給股數、不給買進按鈕，不論選哪個配法。
// - 其他（讀不到狀態等）：不做成買進卡片，只算個數提醒。
export function splitStockPicks(picks, patterns) {
  const byKey = Object.fromEntries((patterns || []).map((p) => [p.key, p]));
  const live = [], paper = [], unknown = [];
  for (const p of picks || []) {
    if (p.kind !== "stock") continue;
    const pat = byKey[p.pattern];
    if (pat?.status === "live") live.push(p);
    else if (pat?.status === "paper") paper.push({ ...p, pattern_name: pat.name || p.pattern, experiment: pat.experiment || null });
    else unknown.push(p);
  }
  return { live, paper, unknown };
}

// 模擬實驗型態的說明（名稱和期限都從 API 來）
export function paperPatternText(patterns) {
  const ps = (patterns || []).filter((p) => p.status === "paper");
  return ps.map((p) => (p.experiment ? `${p.name}（${p.experiment.since} 登記，${p.experiment.until} 到期）` : p.name)).join("、");
}

// 「我的錢」配法「七成跟規則＋個股（實驗）」底下的說明：回測數字含個股型態的交易，但沒有實際下單（live）的個股型態時，
// 個股那份實際上是放現金。狀態從 API 的 patterns 判斷（不寫死型態名稱）；還沒讀到 patterns 時不顯示，有 live 型態時也不顯示。
export function stocksPlanNote(patterns) {
  if (!Array.isArray(patterns)) return "";
  if (patterns.some((p) => p.status === "live")) return "";
  const names = patterns.filter((p) => p.status === "paper").map((p) => p.name || p.key).filter(Boolean);
  const which = names.length ? `${names.join("、")}現在是模擬實驗` : "現在沒有照規則每天算的個股型態";
  return `上面的回測數字含個股的交易，但${which}，網站不會叫你買個股；選這個配法，個股那份實際上先放現金。`;
}
