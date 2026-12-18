<template>
  <div class="st" :style="{ maxHeight: maxHeight }">
    <table class="num">
      <thead>
        <tr>
          <th v-for="(c, i) in cols" :key="i" :class="{ l: c.l, sortable: !c.l }" @click="sortBy(i)">
            {{ c.h }}<span v-if="key === i">{{ dir < 0 ? " ↓" : " ↑" }}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(r, ri) in sorted" :key="ri">
          <td v-for="(c, i) in cols" :key="i" :class="{ l: c.l }">
            <template v-for="(p, pi) in parts(c, r)" :key="pi"><span v-if="pi" class="sep"> / </span><span :class="p[1]">{{ p[0] }}</span></template>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<script setup>
// 點欄位名稱排序的表。欄位：{ h 標題, g(row) 排序用的值, f(v,row) 顯示文字或 [[文字, class], ...], c(v,row) class, l 靠左不排序 }
import { computed, ref } from "vue";

const props = defineProps({
  cols: { type: Array, required: true },
  rows: { type: Array, required: true },
  sort: { type: Number, default: null },
  maxHeight: { type: String, default: "none" },
});
const key = ref(props.sort);
const dir = ref(-1);
const sorted = computed(() => {
  const rows = props.rows.slice();
  if (key.value == null) return rows;
  const g = props.cols[key.value].g;
  rows.sort((a, b) => (g(a) ?? -1e12) - (g(b) ?? -1e12));
  return dir.value < 0 ? rows.reverse() : rows;
});
function sortBy(i) {
  if (props.cols[i].l) return;
  if (key.value === i) dir.value = -dir.value;
  else { key.value = i; dir.value = -1; }
}
function parts(c, r) {
  const v = c.g(r);
  const out = c.f ? c.f(v, r) : v;
  return Array.isArray(out) ? out : [[out ?? "—", c.c ? c.c(v, r) : ""]];
}
</script>

<style scoped>
.st { overflow: auto; }
table { font-size: 0.85rem; }
th, td { padding: 6px 6px; }
th { position: sticky; top: 0; background: var(--card); z-index: 1; }
th.sortable { cursor: pointer; user-select: none; }
th.l, td.l { text-align: left; }
.sep { color: var(--muted); }
</style>
