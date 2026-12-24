// 圖上的數字框：手機點一下就出現，點別的地方才收（手指放開不收）；滑鼠照舊，移開就收。
// 點用 click 不用 pointerdown：手指按著圖往下捲頁面時才不會閃一下數字框。
import { onMounted, onUnmounted } from "vue";

export const isTouch = (e) => e.pointerType === "touch";
export function useTapAway(box, close) {
  const away = (e) => { if (!box.value?.contains(e.target)) close(); };
  onMounted(() => document.addEventListener("pointerdown", away));
  onUnmounted(() => document.removeEventListener("pointerdown", away));
}
