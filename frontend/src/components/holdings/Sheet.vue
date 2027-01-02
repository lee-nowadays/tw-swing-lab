<!-- 蓋在上面的面板：手機從下面滑上來（bottom）、電腦在右邊（right）或中間（center）。
     按 ✕、Esc、外面的空白、手機的返回（sheets.js）都會關；關掉後回到原本按的地方。 -->
<template>
  <Teleport to="body">
    <div class="shade" :style="fit" @mousedown.self="$emit('close')">
      <section ref="box" class="sheet hold" :class="[side, { tall }]" role="dialog" aria-modal="true" :aria-label="title" tabindex="-1" @keydown.esc="esc">
        <header><h2>{{ title }}</h2><button type="button" class="icon" aria-label="關閉" @click="$emit('close')"><Icon name="close" /></button></header>
        <div ref="body" class="body"><slot /></div>
      </section>
    </div>
  </Teleport>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from "vue";
import Icon from "../Icon.vue";

defineProps({ title: { type: String, required: true }, side: { type: String, default: "bottom" },
  tall: { type: Boolean, default: false } }); // tall：一步一步換內容時，高度不要跳來跳去
const emit = defineEmits(["close"]);
const box = ref(null), body = ref(null), fit = ref({});
function esc(e) { if (e.isComposing) return; e.stopPropagation(); emit("close"); }

// 手機鍵盤打開時，面板縮到鍵盤上面，正在打的欄位留在看得到的地方；放大畫面時不動
const vv = window.visualViewport;
function follow(e) {
  if (vv.scale > 1.01) return;
  fit.value = { top: `${vv.offsetTop}px`, height: `${vv.height}px` };
  if (e?.type === "resize" && box.value?.contains(document.activeElement)) requestAnimationFrame(() => document.activeElement.scrollIntoView({ block: "nearest" }));
}
// 按過的按鈕不見了（存好、刪掉之後）：游標回到面板上，鍵盤和 Esc 才接得下去
const lost = new MutationObserver(() => { if (sheets.at(-1) === me && document.activeElement === document.body) box.value.focus({ preventScroll: true }); });
let back, me;
onMounted(() => {
  back = document.activeElement;
  lost.observe(box.value, { childList: true, subtree: true });
  sheets.push(me = { el: box.value, close: () => emit("close") });
  cover();
  box.value.focus();
  if (vv) { follow(); vv.addEventListener("resize", follow); vv.addEventListener("scroll", follow); }
});
onBeforeUnmount(() => {
  lost.disconnect();
  vv?.removeEventListener("resize", follow);
  vv?.removeEventListener("scroll", follow);
  sheets.splice(sheets.indexOf(me), 1);
  cover();
  if (back?.isConnected) back.focus({ preventScroll: true });
});
defineExpose({ focus: () => box.value?.focus(), top: () => { body.value.scrollTop = 0; } });
</script>

<script>
import { sheets, sheetsChanged } from "../../sheets.js";

// 開著的面板，最後一個在最上面：下面那些和整頁都不能點、鍵盤也跳不進去
function cover() {
  document.getElementById("app").inert = sheets.length > 0;
  sheets.forEach((x, i) => { x.el.inert = i < sheets.length - 1; });
  document.documentElement.classList.toggle("locked", sheets.length > 0);
  sheetsChanged();
}
</script>
