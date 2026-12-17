<template>
  <nav class="top">
    <RouterLink to="/" exact-active-class="on">今天</RouterLink>
    <RouterLink to="/holdings" active-class="on">持倉</RouterLink>
    <RouterLink to="/details" active-class="on">細節</RouterLink>
  </nav>
  <main><RouterView /></main>
</template>

<style scoped>
.top { display: flex; justify-content: center; gap: 6px; padding: 10px; position: sticky; top: 0;
  background: var(--bg); border-bottom: 1px solid var(--line); z-index: 5; }
.top a { padding: 6px 16px; border-radius: 999px; color: var(--muted); }
.top a.on { background: var(--card); color: var(--text); border: 1px solid var(--line); font-weight: 600; }
</style>
