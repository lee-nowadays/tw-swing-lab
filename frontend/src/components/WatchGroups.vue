<!-- 自選股的組：點一組切換，☆ 加進、移出的是現在這一組；可以新增、改名、刪掉 -->
<template>
  <div class="wg">
    <div class="tabs" role="tablist" aria-label="自選股的組">
      <button v-for="(l, i) in watch.lists" :key="l.name" role="tab" :aria-selected="i === watch.cur" :class="{ on: i === watch.cur }"
        @click="pickList(i)">{{ l.name }}<span class="cnt">{{ l.ids.length }}</span></button>
      <button class="add" @click="add">＋ 新的一組</button>
    </div>
    <div v-if="watch.lists.length" class="ops">
      <span class="muted">☆ 會加到「{{ watch.name }}」</span>
      <button class="link" @click="rename">改名</button>
      <button v-if="watch.lists.length > 1" class="link danger" @click="remove">刪掉這組</button>
    </div>
    <p v-if="err" class="error small">{{ err }}</p>
  </div>
</template>

<script setup>
import { ref } from "vue";
import { addList, pickList, removeList, renameList, watch } from "./market/data.js";

const err = ref("");
const run = async (fn) => { err.value = ""; try { await fn(); } catch (e) { err.value = `沒存成功：${e.message}`; } };
const add = () => { const n = window.prompt("新的一組叫什麼？例如「ETF」「觀察中」"); if (n) run(() => addList(n)); };
const rename = () => { const n = window.prompt("改成什麼名字？", watch.name); if (n && n !== watch.name) run(() => renameList(watch.cur, n)); };
const remove = () => {
  if (window.confirm(`刪掉「${watch.name}」這組（${watch.ids.length} 檔）？股票本身不受影響。`)) run(() => removeList(watch.cur));
};
</script>

<style scoped>
.wg { display: grid; gap: 6px; margin-bottom: 8px; }
.tabs { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 2px; }
.tabs button { white-space: nowrap; border-radius: 999px; padding: 6px 12px; font-size: 0.88rem; }
.tabs button.on { background: var(--accent); border-color: var(--accent); color: var(--bg); font-weight: 600; }
.tabs .cnt { margin-left: 6px; opacity: 0.8; font-size: 0.8rem; }
.tabs .add { color: var(--accent); }
.ops { display: flex; gap: 12px; align-items: baseline; font-size: 0.85rem; flex-wrap: wrap; }
.danger { color: var(--up); }
.small { font-size: 0.82rem; margin: 0; }
</style>
