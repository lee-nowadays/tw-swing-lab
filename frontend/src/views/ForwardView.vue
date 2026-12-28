<template>
  <!-- 模擬實驗的進度：Claude 看的，不在選單裡（使用者 12/28） -->
  <MeTabs />
  <section id="forward">
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">讀不到模擬實驗：{{ error }} <NButton size="small" @click="load(true)">再試一次</NButton></div>
  <template v-else-if="page">
    <p v-if="page.placeholder" class="stale-line">{{ page.startText }}：檢查結果還沒產生，下面先列期限和還剩幾個交易日。</p>

    <h2>三個模擬實驗（假錢）</h2>
    <div class="card list">
      <div v-for="x in page.experiments" :key="x.id" class="item">
        <div class="line1">
          <strong>{{ x.name }}</strong>
          <span class="chip mk">{{ x.market }}</span>
          <span class="chip" :class="`t-${x.tone}`">{{ x.chip }}</span>
        </div>
        <div class="muted small">{{ x.period }}</div>
        <div v-if="x.progress" class="small">{{ x.progress }}</div>
        <div v-if="x.trades" class="small">{{ x.trades }}</div>
        <div v-for="l in x.lines" :key="l" class="small hit">{{ l }}</div>
        <div v-if="x.through" class="muted small">{{ x.through }}</div>
      </div>
    </div>

    <h2>網站每天照算的兩條規則（不是你的真錢）</h2>
    <div class="card list">
      <div v-for="r in page.rules" :key="r.id" class="item">
        <div class="line1">
          <strong>{{ r.name }}</strong>
          <span class="chip" :class="`t-${r.tone}`">{{ r.chip }}</span>
        </div>
        <div v-for="l in r.lines" :key="l" class="small hit">{{ l }}</div>
        <div v-if="r.through" class="muted small">{{ r.through }}</div>
        <p v-if="page.placeholder" class="plain">{{ r.text }}</p>
      </div>
    </div>

    <details class="card">
      <summary>每條檢查在看什麼</summary>
      <p class="muted">新規則先用假錢跑幾個月，期滿看賺的有沒有到比較對象的一半、有沒有跌太深；過了才會談要不要用真錢，沒過就收掉。{{ page.disclosure }}</p>
      <dl class="checks">
        <template v-for="c in page.checks" :key="c.key">
          <dt>{{ c.title }}</dt>
          <dd>{{ c.text }}</dd>
        </template>
      </dl>
      <!-- 登記時定好的白話說明（含過的機會有多大），每個實驗一段 -->
      <template v-if="!page.placeholder">
        <p v-for="r in page.rules" :key="r.id" class="plain">{{ r.text }}</p>
        <p v-for="x in page.experiments" :key="x.id" class="plain pre">{{ x.plain }}</p>
      </template>
    </details>
    <Terms :keys="['前瞻檢查', '回測', '模擬實驗', '模擬帳戶', '獲利因子', '基準']" />
  </template>
  <div v-else class="card">模擬實驗還沒有資料</div>
  </section>
</template>

<script setup>
import { NButton } from "naive-ui";
import { onMounted, ref } from "vue";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import Terms from "../components/Terms.vue";
import { forwardPage } from "../forward.js";
import { getForward } from "../todo.js";

const page = ref(null);
const loading = ref(true);
const error = ref("");

async function load(fresh = false) {
  loading.value = true;
  error.value = "";
  try { page.value = forwardPage(await getForward(fresh)); } catch (e) { error.value = e.message; }
  loading.value = false;
}
onMounted(() => load());
</script>

<style scoped>
.head { padding: 0 4px; }
.head p { margin: 0 0 12px; font-size: var(--fs-small); line-height: 1.55; }
.list { padding: 0 16px; }
.item { padding: 14px 0; border-bottom: 1px solid var(--line); display: grid; gap: 4px; }
.item:last-child { border-bottom: 0; }
.line1 { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.chip.mk { margin-left: auto; }
.chip.t-warn { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 55%, transparent); }
.chip.t-on { color: var(--on); }
.small { font-size: var(--fs-small); }
.plain { margin: 4px 0 0; line-height: 1.55; font-size: var(--fs-body); }
.pre { white-space: pre-line; margin-top: 10px; }
.checks { margin: 10px 0 0; font-size: var(--fs-body); line-height: 1.5; }
.checks dt { font-weight: 600; margin-top: 10px; }
.checks dt:first-child { margin-top: 0; }
.checks dd { margin: 2px 0 0; color: var(--muted); }
.note { margin: -4px 4px 12px; line-height: 1.5; font-size: var(--fs-small); }
</style>
