import { onBeforeUnmount, reactive, watch } from "vue";

// 數字欄打的字先清乾淨：12,340、１２３４０、NT$45.67、1000 股（券商和網站都這樣寫，照著打或貼上很自然）。
// 只拿掉不會改變大小的字；「5張」「3萬」不能拿掉，留著讓欄位說看不懂。
export const cleanNumber = (s) => String(s ?? "").normalize("NFKC").replace(/NT\$|US\$|[$,\s元股]/gi, "");

// 數字欄哪裡不對，一句話；沒問題或空白回 ""。以前是默默改掉（-5、0 變 1，1.5 變 2）
export function numberProblem(text, { int = false, min = 0, max } = {}) {
  const s = String(text ?? "").trim();
  if (!s) return "";
  if (!/^-?(\d+\.?\d*|\.\d+)$/.test(s)) return "格式錯誤";
  const n = Number(s);
  if (int && !Number.isInteger(n)) return "只能是整數";
  if (n < min) return min > 0 ? `不能小於 ${min}` : "不能是負數";
  return max != null && n > max ? `不能超過 ${max.toLocaleString("zh-TW")}` : "";
}

function cleanInput(e) {
  const el = e.target;
  if (e.isComposing || el?.tagName !== "INPUT") return; // 中文輸入法選字中不能動，選完字再清
  const v = cleanNumber(el.value);
  if (v === el.value) return;
  const at = cleanNumber(el.value.slice(0, el.selectionStart ?? el.value.length)).length;
  el.value = v;
  el.setSelectionRange?.(at, at);
}

// 點進欄位就全選，直接打新的蓋掉舊的（不然 45.67 後面接著打 45.7 會變成 45.6745.7）。
// 要等 click 才選：focus 的時候選，滑鼠放開時游標又會跑回去。已經在欄位裡再點一次就是要移游標，不選。
// 也順便在元件看到之前把數字清乾淨（capture）；不是數字的欄位（日期）用 selectOnEnter(false)。
export function selectOnEnter(number = true) {
  let fresh = false;
  return {
    onFocusin() { fresh = true; },
    onClick(e) {
      if (fresh && e.target?.tagName === "INPUT") e.target.select();
      fresh = false;
    },
    ...(number ? { onInputCapture: cleanInput, onCompositionendCapture: (e) => cleanInput({ target: e.target }) } : {}),
  };
}

// 有幾張表單正填到一半。App.vue 要整頁重畫（後端醒來、從背景回來）之前先看 editing.n，大於 0 就不要重畫。
export const editing = reactive({ n: 0 });
// 在 setup 裡用：trackEditing(() => 表單開著嗎)；離開頁面會自己扣掉
export function trackEditing(on) {
  let mine = 0;
  const set = (v) => { editing.n += (v ? 1 : 0) - mine; mine = v ? 1 : 0; };
  watch(on, set, { immediate: true });
  onBeforeUnmount(() => set(false));
}
