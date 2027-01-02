// 「什麼時候下單」：台股是資料日的下一個交易日 09:00；美股是美股資料日的下一個交易日 09:30（紐約時間），換成台北時間。
// 休市日由後端給（台股從證交所抓、美股照紐約證交所規則算）；台股休市日抓不到時只跳過週末。
const WEEK = "日一二三四五六";

function nextOpen(day, holidays = []) {
  const skip = new Set(holidays);
  const d = new Date(`${day}T00:00:00Z`);
  do d.setUTCDate(d.getUTCDate() + 1);
  while (d.getUTCDay() === 0 || d.getUTCDay() === 6 || skip.has(d.toISOString().slice(0, 10)));
  return d;
}

function label(d, hhmm) {
  return `${d.getUTCMonth() + 1}/${d.getUTCDate()}（${WEEK[d.getUTCDay()]}）${hhmm}`;
}

export function twSession(day, holidays) {
  return day ? label(nextOpen(day, holidays), "09:00") : "";
}

// 只要日期（「12/18（五）」），下單的時間由每一張單自己說
export function twDay(day, holidays) {
  return day ? label(nextOpen(day, holidays), "") : "";
}

// now：現在幾點。有給的話，開盤時間已經過了就再往後找（資料每天早上才更新，不然盤中和隔天早上會寫成昨晚的）
export function usSession(day, holidays, now = 0) {
  if (!day) return "";
  let d = nextOpen(day, holidays), open = usOpen(d);
  while (open.getTime() <= now) { d = nextOpen(d.toISOString().slice(0, 10), holidays); open = usOpen(d); }
  const tp = new Date(open.getTime() + 8 * 3600_000); // 台北 UTC+8，沒有夏令時間
  return label(tp, `${String(tp.getUTCHours()).padStart(2, "0")}:${String(tp.getUTCMinutes()).padStart(2, "0")}`);
}
function usOpen(d) {
  // 先假設冬令（紐約 UTC-5），用 Intl 看紐約當地是不是 9:30，不是就是夏令（UTC-4）
  const open = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 14, 30));
  const nyHour = Number(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "numeric", hour12: false }).format(open));
  return nyHour === 9 ? open : new Date(open.getTime() - 3600_000);
}

// 加天數（分批買的下一批日期用）
export function addDays(day, n) {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

export function todayTaipei() {
  return new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 10);
}
