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
