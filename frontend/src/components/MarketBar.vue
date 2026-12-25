<!-- 台股／美股的開關：每一頁最上面都有，旁邊寫清楚現在的金額是哪一種錢 -->
<template>
  <div class="mktbar" :class="market.cur">
    <div class="sw" role="group" aria-label="看台股還是美股">
      <button v-for="[k, name] in MARKETS" :key="k" type="button" :aria-pressed="market.cur === k" @click="go(k)">{{ name }}</button>
    </div>
    <span class="note">{{ moneyNote(market.cur) }}</span>
  </div>
</template>

<script setup>
import { useRoute, useRouter } from "vue-router";
import { MARKETS, market, moneyNote, pathFor, setMarket } from "../market.js";

const route = useRoute(), router = useRouter();
function go(m) {
  if (m === market.cur) return;
  setMarket(m);
  const to = pathFor(route.path, m);
  if (to) router.push(to); else window.scrollTo(0, 0);
}
</script>

<style scoped>
.mktbar { position: sticky; top: 0; z-index: 6; display: flex; align-items: center; gap: 12px; height: var(--mkt-h); margin: -12px -16px 0; padding: 0 16px;
  background: var(--bg); }
.sw { display: flex; padding: 3px; border-radius: var(--r-btn); background: var(--card-2); }
.sw button { min-width: 64px; height: 32px; padding: 0 14px; border: 0; border-radius: 8px; background: none; color: var(--muted); font-size: var(--fs-body); }
.sw button[aria-pressed="true"] { background: var(--accent); color: var(--bg); font-weight: 700; }
.note { color: var(--muted); font-size: var(--fs-small); white-space: nowrap; }
@media (pointer: coarse) { .sw button { position: relative; } .sw button::after { content: ""; position: absolute; inset: -6px 0; } }
@media (min-width: 900px) { .mktbar { margin: -16px -24px 0; padding: 0 24px; } }
</style>
