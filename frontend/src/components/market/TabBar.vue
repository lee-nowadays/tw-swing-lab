<template>
  <div ref="el" class="tabbar" :class="{ fade }">
    <NTabs ref="inst" :value="value" type="line" @update:value="(v) => $emit('update:value', v)">
      <NTab v-for="t in tabs" :key="t[0]" :name="t[0]">{{ t[1] }}<span v-if="t[2] != null" class="cnt">{{ t[2] }}</span></NTab>
    </NTabs>
  </div>
</template>

<script setup>
// 頁面層的分頁列（市場、選股）：手機放不下就左右滑，選中的那個捲進畫面，右邊還有才淡出
import { nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { NTab, NTabs } from "naive-ui";

const props = defineProps({ value: { type: String, required: true }, tabs: { type: Array, required: true } }); // tabs：[[名字, 顯示文字, 數量?], ...]
defineEmits(["update:value"]);
const el = ref(null);
const inst = ref(null);
const fade = ref(false);
let box, ro;
function measure() { fade.value = box.scrollLeft + box.clientWidth < box.scrollWidth - 2; }
function reveal(behavior) {
  const on = el.value?.querySelector(".n-tabs-tab--active");
  if (!on) return;
  const a = on.getBoundingClientRect(), b = box.getBoundingClientRect();
  box.scrollBy({ left: a.left - b.left - (b.width - a.width) / 2, behavior });
}
onMounted(() => {
  box = el.value.querySelector(".v-x-scroll");
  if (!box) return;
  box.addEventListener("scroll", measure, { passive: true });
  ro = new ResizeObserver(measure);
  ro.observe(box);
  reveal("auto");
});
onUnmounted(() => ro && ro.disconnect());
// 數量晚一點才讀到、組改名，後面的分頁會往右移，底線要跟著量一次
watch(() => props.tabs.map((t) => t.join()).join(), () => nextTick(() => { inst.value?.syncBarPosition(); if (box) reveal("auto"); }));
watch(() => props.value, () => nextTick(() => box && reveal("smooth")));
</script>

<style scoped>
.tabbar { margin-bottom: 12px; }
@media (pointer: coarse) { .tabbar :deep(.n-tabs-tab) { min-height: 44px; } }
.fade { mask-image: linear-gradient(90deg, #000 calc(100% - 48px), transparent); -webkit-mask-image: linear-gradient(90deg, #000 calc(100% - 48px), transparent); }
.cnt { margin-left: 4px; font-size: var(--fs-micro); color: var(--muted); }
</style>
