import { reactive } from "vue";
// 正在填的表單有幾張（打開 +1、關掉 -1）：不是 0 的時候 App 不自動重畫，免得清掉填到一半的
export const editing = reactive({ n: 0 });

// 點進欄位就全選，直接打新的蓋掉舊的（不然 36.88 後面接著打 36.9 會變成 36.8836.9）。
// 要等 click 才選：focus 的時候選，滑鼠放開時游標又會跑回去。已經在欄位裡再點一次就是要移游標，不選。
export function selectOnEnter() {
  let fresh = false;
  return {
    onFocusin() { fresh = true; },
    onClick(e) {
      if (fresh && e.target?.tagName === "INPUT") e.target.select();
      fresh = false;
    },
  };
}
