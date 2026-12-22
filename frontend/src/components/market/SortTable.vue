<template>
  <div class="st" :class="{ stick: sticky }" :style="{ maxHeight: maxHeight }">
    <table class="num">
      <thead>
        <tr>
          <th v-for="(c, i) in shownCols" :key="i" :class="{ l: c.l, sortable: !c.l || c.s, on: key === cols.indexOf(c) }" @click="sortBy(i)">
            {{ c.h }}<span v-if="key === cols.indexOf(c)" class="arrow">{{ dir < 0 ? " ↓" : " ↑" }}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(r, ri) in shown" :key="rowKey ? rowKey(r) : ri" :class="rowClass && rowClass(r)">
          <td v-for="(c, i) in shownCols" :key="i" :class="[{ l: c.l }, c.td]">
            <button v-if="c.click" class="cellbtn" :class="c.c && c.c(c.g(r), r)" :aria-label="c.aria && c.aria(r)"
              @click.stop="c.click(r)">{{ c.f ? c.f(c.g(r), r) : c.g(r) }}</button>
            <RouterLink v-else-if="c.to" :to="c.to(r)">
              <template v-for="(p, pi) in parts(c, r)" :key="pi"><span v-if="pi" class="sep">&nbsp;</span><span :class="p[1]">{{ p[0] }}</span></template>
            </RouterLink>
            <template v-else><template v-for="(p, pi) in parts(c, r)" :key="pi"><span v-if="pi" class="sep"> / </span><span :class="p[1]">{{ p[0] }}</span></template></template>
          </td>
        </tr>
      </tbody>
    </table>
    <NButton v-if="limit && sorted.length > shown.length" block secondary class="more" @click="n += limit">
      再顯示 {{ Math.min(limit, sorted.length - shown.length) }} 檔（共 {{ sorted.length }} 檔）</NButton>
  </div>
</template>

<script setup>
// 點欄位名稱排序的表。欄位：{ h 標題, g(row) 排序用的值, f(v,row) 顯示文字或 [[文字, class], ...], c(v,row) class, l 靠左不排序,
//   to(row) 點了去哪一頁, click(row) 點了做什麼（例如加自選）, s 靠左但可以排序 }
// limit：一次只畫幾列（選股表兩千多檔，全部畫出來手機會卡）
import { computed, ref, watch } from "vue";
import { NButton } from "naive-ui";

const props = defineProps({
  cols: { type: Array, required: true },
  rows: { type: Array, required: true },
  sort: { type: Number, default: null },
  asc: Boolean, // 一開始由小排到大
  maxHeight: { type: String, default: "none" },
  limit: { type: Number, default: 0 },
  rowKey: Function,
  rowClass: Function,
  sticky: Boolean, // 前兩欄（☆、股票）橫向捲動時固定在左邊
  compact: Boolean, // 手機：標 more 的欄位先不畫
});
const shownCols = computed(() => (props.compact ? props.cols.filter((c) => !c.more) : props.cols));
const n = ref(props.limit);
watch(() => props.rows, () => { n.value = props.limit; });
const key = ref(props.sort);
const dir = ref(props.asc ? 1 : -1);
const sorted = computed(() => {
  const rows = props.rows.slice();
  if (key.value == null) return rows;
  const g = props.cols[key.value].g;
  const v = (r) => { const x = g(r); return typeof x === "boolean" ? +x : x; };
  if (props.cols[key.value].s) rows.sort((a, b) => String(v(a) ?? "").localeCompare(String(v(b) ?? ""), "zh-TW"));
  else rows.sort((a, b) => (v(a) ?? -1e12) - (v(b) ?? -1e12));
  return dir.value < 0 ? rows.reverse() : rows;
});
const shown = computed(() => (props.limit ? sorted.value.slice(0, n.value) : sorted.value));
function sortBy(shownIdx) {
  const i = props.cols.indexOf(shownCols.value[shownIdx]);
  if (props.cols[i].l && !props.cols[i].s) return;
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
table { font-size: var(--fs-small); }
th, td { padding: 6px 6px; }
th { position: sticky; top: 0; background: var(--card); z-index: 1; }
th.sortable { cursor: pointer; user-select: none; }
th.l, td.l { text-align: left; }
.sep { color: var(--muted); white-space: pre; }
td.stack a { display: grid; gap: 0; line-height: 1.25; }
td.stack .sep { display: none; }
td.stack .nm { font-weight: 600; color: var(--text); }
td.stack .sid { font-size: var(--fs-micro); color: var(--muted); }
th.on { color: var(--text); }
td a { color: inherit; text-decoration: none; }
td a:hover { text-decoration: underline; }
.cellbtn { border: 0; background: none; padding: 0; min-width: 36px; min-height: 36px; margin: -8px 0; font: inherit; font-size: 1.1em; color: var(--muted); cursor: pointer; }
.cellbtn.on { color: var(--warn); }
tr.me td { background: var(--card-2); }
/* 右邊淡出：提示還可以往右滑（驗收 5） */
.stick { mask-image: linear-gradient(90deg, #000 92%, transparent); -webkit-mask-image: linear-gradient(90deg, #000 92%, transparent); }
.stick th:nth-child(1), .stick td:nth-child(1) { position: sticky; left: 0; z-index: 2; background: var(--card); width: 2em; min-width: 2em; }
.stick th:nth-child(2), .stick td:nth-child(2) { position: sticky; left: 2em; z-index: 2; background: var(--card);
  box-shadow: 1px 0 0 var(--line); min-width: 5.5em; max-width: 8.5em; white-space: normal; word-break: keep-all; }
.stick th:nth-child(1), .stick th:nth-child(2) { z-index: 3; }
tr.me td.l { background: var(--card-2); }
.more { margin-top: 8px; }
</style>
