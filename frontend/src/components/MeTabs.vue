<template>
  <nav class="metabs" aria-label="我的">
    <RouterLink v-for="t in tabs" :key="t[0]" :to="t[0]" active-class="on">{{ t[1] }}</RouterLink>
  </nav>
  <!-- 頁首固定句（協調者 12/21）：你不在時代定的事，「今天要做的事」頁最上面有完整清單 -->
  <p class="decide-short">{{ HEADER_SHORT }}</p>
</template>

<script setup>
import { HEADER_SHORT } from "../site.js";
// 「我的」底下的分頁：模擬帳戶（策略自己跑）、自己的操作、持倉、部位分析、策略回測
const tabs = [["/paper", "模擬帳戶"], ["/today", "今天要做的事"], ["/holdings", "持倉"], ["/exposure", "部位分析"], ["/details", "策略回測"]];
</script>

<style scoped>
.metabs { display: flex; gap: 2px; overflow-x: auto; margin: 0 -4px 10px; padding: 4px; }
.metabs a { padding: 6px 10px; border-radius: 8px; white-space: nowrap; color: var(--muted); font-size: 0.9rem; text-decoration: none; }
.metabs a.on { background: var(--card); color: var(--text); font-weight: 600; box-shadow: 0 0 0 1px var(--line); }
.decide-short { margin: -4px 4px 10px; font-size: 0.82rem; line-height: 1.45; color: var(--muted); }
</style>
