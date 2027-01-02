<!-- 自選股的組：點一組切換，☆ 加進、移出的是現在這一組；可以新增、改名、刪掉 -->
<template>
  <div v-if="!watch.loaded" class="wg">
    <p v-if="watch.failed" class="error small">讀不到自選股。<NButton size="small" @click="loadWatch().catch(() => {})">再試一次</NButton></p>
    <Loading v-else />
  </div>
  <div v-else class="wg">
    <!-- 組多的時候用可以左右滑的那種，不然手機右邊的組跑到畫面外 -->
    <TabBar v-if="many" :value="String(watch.cur)" :tabs="watch.lists.map((l, i) => [String(i), l.name, hereIds(l.ids).length])" @update:value="(v) => pickList(Number(v))" />
    <NTabs v-else :value="watch.cur" type="segment" size="small" animated @update:value="pickList">
      <NTab v-for="(l, i) in watch.lists" :key="l.name" :name="i">{{ l.name }}<span class="cnt">{{ hereIds(l.ids).length }}</span></NTab>
    </NTabs>
    <div class="ops">
      <span class="muted">按 ☆ 加到這一組</span>
      <NButton text type="primary" size="small" @click="openEdit('add')">＋ 新增一組</NButton>
      <NButton text size="small" @click="openEdit('rename')">改名</NButton>
      <NPopconfirm v-if="watch.lists.length > 1" style="max-width: min(280px, calc(100vw - 32px))" positive-text="刪掉" negative-text="取消" @positive-click="run(() => removeList(watch.cur))">
        <template #trigger><NButton text size="small" class="delgrp">刪掉這組</NButton></template>
        刪掉「{{ watch.name }}」這組（台股、美股一共 {{ watch.ids.length }} 檔）？股票本身不受影響。
      </NPopconfirm>
    </div>
    <div v-if="editing" class="edit">
      <NInput ref="nameEl" v-model:value="name" size="small" maxlength="20" :placeholder="editing === 'add' ? '新的一組叫什麼？例如 ETF、觀察中' : '新的名字'"
        @keyup.enter="saveEdit" />
      <NButton type="primary" size="small" @click="saveEdit">{{ editing === "add" ? "新增" : "改名" }}</NButton>
      <NButton size="small" @click="editing = ''">取消</NButton>
    </div>
    <p v-if="err" class="error small">{{ err }}</p>
  </div>
</template>

<script setup>
import { computed, nextTick, ref } from "vue";
import { NButton, NInput, NPopconfirm, NTab, NTabs } from "naive-ui";
import Loading from "./Loading.vue";
import TabBar from "./market/TabBar.vue";
import { addList, hereIds, loadWatch, pickList, removeList, renameList, watch } from "./market/data.js";

const many = computed(() => watch.lists.length > 3 || watch.lists.reduce((n, l) => n + l.name.length, 0) > 12);
const err = ref("");
const editing = ref("");
const name = ref("");
const nameEl = ref(null);
const run = async (fn) => { err.value = ""; try { await fn(); } catch (e) { err.value = `存檔失敗：${e.message}`; } };
async function openEdit(kind) {
  editing.value = kind;
  name.value = kind === "rename" ? watch.name : "";
  await nextTick();
  nameEl.value?.focus();
}
async function saveEdit() {
  const n = name.value.trim();
  if (!n) return;
  if (editing.value === "add") await run(() => addList(n));
  else if (n !== watch.name) await run(() => renameList(watch.cur, n));
  if (!err.value) editing.value = "";
}
</script>

<style scoped>
.wg { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; margin-bottom: 8px; }
.cnt { margin-left: 6px; opacity: 0.7; font-size: var(--fs-small); }
.ops { display: flex; gap: 14px; align-items: center; font-size: var(--fs-small); flex-wrap: wrap; }
.edit { display: flex; gap: 8px; align-items: center; }
.small { font-size: var(--fs-small); margin: 0; }
.delgrp { color: var(--muted); }
</style>
