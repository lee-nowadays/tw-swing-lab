<!-- 找股票的輸入框：打代號或名稱，下面列出「代號 名稱 最近收盤」，點一個就選好（使用者 12/22：輸入框沒有方便好看的工具） -->
<template>
  <div class="picker" @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)" @keydown.esc="open = false">
    <input :value="modelValue" type="search" autocomplete="off" autocapitalize="characters" spellcheck="false"
      :placeholder="placeholder" :aria-label="label" :required="required" role="combobox" :aria-expanded="open && items.length > 0"
      @input="onInput($event.target.value)" @focus="open = true" @blur="blur" @keydown.enter="enter" />
    <ul v-if="open && items.length" class="menu" role="listbox">
      <li v-for="(s, i) in items" :key="s.stock_id" role="option" :aria-selected="i === hi" :class="{ hi: i === hi }"
        @mousedown.prevent="pick(s)">
        <b>{{ s.stock_id }}</b><span class="nm">{{ s.name }}</span>
        <span v-if="s.close != null" class="px num">{{ fmt(s.close) }}</span>
      </li>
    </ul>
  </div>
</template>

<script setup>
import { ref } from "vue";
import { api } from "../api.js";

const props = defineProps({
  modelValue: { type: String, default: "" },
  placeholder: { type: String, default: "代號或名稱，例如 2330、台積電、QQQ" },
  label: { type: String, default: "股票代號" },
  required: { type: Boolean, default: false },
});
const emit = defineEmits(["update:modelValue", "pick", "enter"]);
const items = ref([]);
const open = ref(false);
const hi = ref(-1);
const fmt = (x) => Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 });
let timer;
let seq = 0;
function onInput(v) {
  emit("update:modelValue", v.trim());
  open.value = true;
  hi.value = -1;
  clearTimeout(timer);
  if (!v.trim()) { items.value = []; return; }
  const my = ++seq;
  timer = setTimeout(async () => {
    try {
      const r = await api.get(`/stocks?q=${encodeURIComponent(v.trim())}`);
      if (my === seq) items.value = r.slice(0, 8);
    } catch { /* 略過 */ }
  }, 200);
}
function pick(s) {
  emit("update:modelValue", s.stock_id);
  emit("pick", s);
  open.value = false;
  items.value = [];
}
function move(d) {
  if (!items.value.length) return;
  open.value = true;
  hi.value = (hi.value + d + items.value.length) % items.value.length;
}
function enter(ev) {
  if (open.value && hi.value >= 0 && items.value[hi.value]) { ev.preventDefault(); pick(items.value[hi.value]); return; }
  const q = (props.modelValue || "").trim();
  const exact = items.value.find((s) => s.stock_id.toUpperCase() === q.toUpperCase() || s.name === q);
  if (exact) emit("pick", exact);
  emit("enter", exact || items.value[0] || null);
  open.value = false;
}
function blur() { setTimeout(() => { open.value = false; }, 120); }
</script>

<style scoped>
.picker { position: relative; width: 100%; }
.menu { position: absolute; z-index: 30; left: 0; right: 0; top: calc(100% + 4px); margin: 0; padding: 4px; list-style: none;
  background: var(--card); border: 1px solid var(--line); border-radius: 12px; box-shadow: 0 8px 24px rgb(0 0 0 / 0.15);
  max-height: 320px; overflow-y: auto; }
.menu li { display: flex; align-items: baseline; gap: 10px; padding: 10px 10px; border-radius: 8px; cursor: pointer; color: var(--text); }
.menu li.hi, .menu li:hover { background: var(--card-2); }
.menu b { min-width: 4.5em; }
.nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); }
.px { color: var(--text); }
</style>
