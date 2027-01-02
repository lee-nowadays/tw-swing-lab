<!-- 台股／美股的開關：每一頁最上面都有，金額是哪一種錢看數字前面的 NT$、US$ -->
<template>
  <div class="mktbar" :class="market.cur">
    <!-- 資產頁台股美股加在一起看：不放開關，免得按了美股以為下面是美元 -->
    <div v-if="route.path === '/money'" class="sw both"><span>台股＋美股</span></div>
    <template v-else>
    <div class="sw" role="group" aria-label="切換台股、美股">
      <button v-for="[k, name] in MARKETS" :key="k" type="button" :aria-pressed="market.cur === k" @click="go(k)">{{ name }}</button>
    </div>
    <span class="note" role="status">{{ note }}</span>
    </template>
  </div>
</template>

<script setup>
import { ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { MARKETS, market, pathFor, setMarket } from "../market.js";

const route = useRoute(), router = useRouter();
const note = ref("");
const nameOf = (m) => MARKETS.find(([k]) => k === m)[1];
// 換到另一個網址的，等那一頁真的打開才換（main.js afterEach）：上面寫美元、下面還是台股的數字最容易看錯
async function go(m) {
  if (m === market.cur) return;
  const to = pathFor(route.path, m);
  if (!to) { setMarket(m); window.scrollTo(0, 0); return; }
  note.value = `切換到${nameOf(m)}…`;
  try { await router.push(to); note.value = ""; } catch { note.value = `切換失敗，還是顯示${nameOf(market.cur)}`; setTimeout(() => { note.value = ""; }, 4000); }
}
</script>

<style scoped>
.mktbar { position: sticky; top: 0; z-index: 6; display: flex; align-items: center; gap: 12px; height: var(--mkt-h); margin: -12px -16px 0; padding: 0 16px;
  background: var(--bg); }
.sw { display: flex; padding: 3px; border-radius: var(--r-btn); background: var(--card-2); }
.sw button { min-width: 64px; height: 32px; padding: 0 14px; border: 0; border-radius: 8px; background: none; color: var(--muted); font-size: var(--fs-body); }
.sw button[aria-pressed="true"] { background: var(--accent); color: var(--bg); font-weight: 700; }
.sw.both span { height: 32px; padding: 0 14px; border-radius: 8px; background: var(--accent); color: var(--bg); font-weight: 700; font-size: var(--fs-body); line-height: 32px; }
.note { color: var(--muted); font-size: var(--fs-small); white-space: nowrap; }
@media (pointer: coarse) { .sw button { position: relative; } .sw button::after { content: ""; position: absolute; inset: -6px 0; } }
@media (min-width: 900px) { .mktbar { margin: -16px -24px 0; padding: 0 24px; } }
</style>
