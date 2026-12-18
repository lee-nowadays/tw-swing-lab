// 「什麼時候下單」：台股是資料日的下一個平日 09:00；美股是美股資料日的下一個平日 09:30（紐約時間），換成台北時間。
// 只跳過週末，不認得國定假日，所以顯示日期讓人自己對。
const WEEK = "日一二三四五六";

function nextWeekday(day) {
  const d = new Date(`${day}T00:00:00Z`);
  do d.setUTCDate(d.getUTCDate() + 1); while (d.getUTCDay() === 0 || d.getUTCDay() === 6);
  return d;
}

function label(d, hhmm) {
  return `${d.getUTCMonth() + 1}/${d.getUTCDate()}（${WEEK[d.getUTCDay()]}）${hhmm}`;
}

export function twSession(day) {
  return day ? label(nextWeekday(day), "09:00") : "";
}

export function usSession(day) {
  if (!day) return "";
  const d = nextWeekday(day);
  // 先假設冬令（紐約 UTC-5），用 Intl 看紐約當地是不是 9:30，不是就是夏令（UTC-4）
  let open = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 14, 30));
  const nyHour = Number(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "numeric", hour12: false }).format(open));
  if (nyHour !== 9) open = new Date(open.getTime() - 3600_000);
  const tp = new Date(open.getTime() + 8 * 3600_000); // 台北 UTC+8，沒有夏令時間
  return label(tp, `${String(tp.getUTCHours()).padStart(2, "0")}:${String(tp.getUTCMinutes()).padStart(2, "0")}`);
}
