// 寬螢幕（電腦）：持倉頁右邊一直放著「記一筆」；窄的從下面滑上來
import { onBeforeUnmount, ref } from "vue";
export function useWide(query = "(min-width: 1200px)") {
  const m = window.matchMedia(query), wide = ref(m.matches), set = () => { wide.value = m.matches; };
  m.addEventListener("change", set);
  onBeforeUnmount(() => m.removeEventListener("change", set));
  return wide;
}
