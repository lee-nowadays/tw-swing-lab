<template>
  <div ref="box" class="st" :class="{ two: sticky, wide, end: atEnd, moved }" @scroll.passive="measure">
    <table class="num">
      <thead>
        <tr>
          <th v-for="(c, i) in shownCols" :key="i" :class="{ l: c.l, sortable: !c.l || c.s, on: key === cols.indexOf(c), xs: c.xs }" @click="sortBy(i)">
            {{ c.h }}<span v-if="key === cols.indexOf(c)" class="arrow">{{ dir < 0 ? " ↓" : " ↑" }}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(r, ri) in shown" :key="rowKey ? rowKey(r) : ri" :class="rowClass && rowClass(r)">
          <td v-for="(c, i) in shownCols" :key="i" :class="[{ l: c.l, xs: c.xs }, c.td]">
            <button v-if="c.click" class="cellbtn" :class="c.c && c.c(c.g(r), r)" :aria-label="c.aria && c.aria(r)"
              @click.stop="c.click(r)">{{ c.f ? c.f(c.g(r), r) : c.g(r) }}</button>
            <RouterLink v-else-if="c.to" :to="c.to(r)">
              <template v-for="(p, pi) in parts(c, r)" :key="pi"><span v-if="pi" class="sep">{{ " " }}</span><span :class="p[1]">{{ p[0] }}</span></template>
            </RouterLink>
            <template v-else><template v-for="(p, pi) in parts(c, r)" :key="pi"><span v-if="pi" class="sep"> / </span><span :class="p[1]">{{ p[0] }}</span></template></template>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
  <NButton v-if="limit && sorted.length > shown.length" block secondary class="more" @click="n += limit">
    再顯示 {{ Math.min(limit, sorted.length - shown.length) }} {{ unit }}（共 {{ sorted.length }} {{ unit }}）</NButton>
</template>

<script setup>
// 點欄位名稱排序的表。欄位：{ h 標題, g(row) 排序用的值, f(v,row) 顯示文字或 [[文字, class], ...], c(v,row) class, l 靠左不排序,
//   to(row) 點了去哪一頁, click(row) 點了做什麼（例如加自選）, s 靠左但可以排序 }
//   xs 手機不顯示這一欄（類股、產業）
// limit：一次只畫幾列（選股表兩千多檔，全部畫出來手機會卡）
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { NButton } from "naive-ui";
import { sortRows } from "./sort.js";

const props = defineProps({
  cols: { type: Array, required: true },
  rows: { type: Array, required: true },
  sort: { type: Number, default: null },
  asc: Boolean, // 一開始由小排到大
  limit: { type: Number, default: 0 },
  unit: { type: String, default: "檔" }, // 「再顯示 12 檔」的單位
  remember: String, // 展開幾列、照哪欄排記在這一筆瀏覽紀錄，按返回才回得到原位；不同的表用不同的名字
  rowKey: Function,
  rowClass: Function,
  sticky: Boolean, // 第一欄是 ☆：橫向捲動時前兩欄都固定（其他的表只固定第一欄）
  compact: Boolean, // 手機：標 more 的欄位先不畫
});
const shownCols = computed(() => (props.compact ? props.cols.filter((c) => !c.more) : props.cols));
const saved = props.remember && history.state?.table?.id === props.remember ? history.state.table : null;
const n = ref(saved?.n || props.limit);
watch(() => props.rows, () => { n.value = props.limit; });
const key = ref(saved ? saved.key : props.sort);
const dir = ref(saved ? saved.dir : props.asc ? 1 : -1);
if (props.remember) {
  watch([n, key, dir], () => history.replaceState({ ...history.state, table: { id: props.remember, n: n.value, key: key.value, dir: dir.value } }, ""));
}
const sorted = computed(() => (key.value == null ? props.rows : sortRows(props.rows, props.cols[key.value], dir.value)));
// 只差三列以內就直接全部列出來，不用再按一次
const shown = computed(() => (props.limit && sorted.value.length > n.value + 3 ? sorted.value.slice(0, n.value) : sorted.value));
function sortBy(shownIdx) {
  const i = props.cols.indexOf(shownCols.value[shownIdx]);
  if (props.cols[i].l && !props.cols[i].s) return;
  if (key.value === i) dir.value = -dir.value;
  else { key.value = i; dir.value = -1; }
}
// 右邊還有欄位（wide 而且還沒捲到底）才淡出
const box = ref(null);
const wide = ref(false);
const atEnd = ref(true);
const moved = ref(false);
function measure() {
  const e = box.value;
  if (!e) return;
  moved.value = e.scrollLeft > 0;
  wide.value = e.scrollWidth > e.clientWidth + 1;
  atEnd.value = e.scrollLeft + e.clientWidth >= e.scrollWidth - 2;
}
let ro;
onMounted(() => { ro = new ResizeObserver(measure); ro.observe(box.value); ro.observe(box.value.firstElementChild); });
onUnmounted(() => ro && ro.disconnect());
function parts(c, r) {
  const v = c.g(r);
  const out = c.f ? c.f(v, r) : v;
  return Array.isArray(out) ? out : [[out ?? "—", c.c ? c.c(v, r) : ""]];
}
</script>

<style scoped>
.st { overflow-x: auto; }
table { font-size: var(--fs-small); }
th, td { padding: 6px 6px; }
th.sortable { cursor: pointer; user-select: none; }
th.l, td.l { text-align: left; }
.sep { color: var(--muted); white-space: pre; }
a .sep { white-space: pre-wrap; } /* 手機：代號和名稱中間可以折行 */
td.stack a { display: grid; gap: 0; line-height: 1.25; }
td.stack .sep { display: none; }
td.stack .nm { font-weight: 600; color: var(--text); }
td.stack .sid { font-size: var(--fs-micro); color: var(--muted); }
th.on { color: var(--text); }
td a { color: inherit; text-decoration: none; }
td a:hover { text-decoration: underline; }
.cellbtn { border: 0; background: none; padding: 0; min-width: 40px; min-height: 36px; margin: -8px 0; font: inherit; font-size: 1.1em; color: var(--muted); cursor: pointer; }
.cellbtn.on { color: var(--warn); }
tr.me td { background: var(--card-2); }
/* 右邊還有欄位才淡出，捲到底就沒有 */
.wide:not(.end) { mask-image: linear-gradient(90deg, #000 calc(100% - 28px), transparent); -webkit-mask-image: linear-gradient(90deg, #000 calc(100% - 28px), transparent); }
/* 橫向捲動時看得出是哪一檔：第一欄固定；第一欄是 ☆ 的表連股票一起固定。☆ 欄寬寫死，股票那欄才剛好接在它右邊 */
th:first-child, td:first-child { position: sticky; left: 0; z-index: 2; background: var(--card); }
.st :is(th, td) { background-clip: padding-box; } /* 固定欄的底色不要蓋掉列和列之間的線 */
.two th:first-child, .two td:first-child { width: 40px; min-width: 40px; max-width: 40px; padding-left: 0; padding-right: 0; }
.two th:nth-child(2), .two td:nth-child(2) { position: sticky; left: 40px; z-index: 2; background: var(--card);
  min-width: 5.5em; max-width: 8.5em; white-space: normal; word-break: keep-all; }
/* 捲過去之後，固定那欄右邊也淡出：被蓋住一半的數字看得出是被蓋住，不會把 -10.9 看成 10.9 */
.moved:not(.two) :is(td, th):first-child::after, .moved.two :is(td, th):nth-child(2)::after { content: ""; position: absolute; top: 0; bottom: 0; left: 100%;
  width: 24px; background: linear-gradient(90deg, var(--card) 15%, transparent); pointer-events: none; }
tr.me td.l { background: var(--card-2); }
@media (max-width: 600px) {
  .xs { display: none; }
  .st:not(.two) td:first-child { max-width: 9.5em; white-space: normal; word-break: keep-all; }
}
.more { margin-top: 8px; }
</style>
