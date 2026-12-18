<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">讀不到資料：{{ error }} <button @click="load">再試一次</button></div>
  <template v-else>
  <h2 class="market">台股</h2>
  <div v-if="!data.ready" class="card">{{ data.message }}</div>
  <template v-else>
    <section class="card light" :class="data.light">
      <div class="dot" />
      <div>
        <div class="big">{{ data.light_text }}</div>
        <div class="exp">建議投入 {{ Math.round(data.exposure * 10) }} 成</div>
        <div class="sum">{{ data.summary }}</div>
      </div>
    </section>
    <p class="muted date">
      {{ data.date }} 收盤後更新
      <span v-if="data.stale" class="error">・資料超過 4 天沒更新，每天的更新可能停了</span>
    </p>

    <template v-if="data.light !== 'red' || data.detail?.stocks_follow_light === false">
      <h2>今天可以買</h2>
      <p v-if="data.detail?.stocks_follow_light === false" class="muted">
        燈號只管 ETF；個股照自己的條件（{{ (data.detail.patterns_kept_names || []).join("、") || "目前沒有" }}），跟燈號無關。
      </p>
      <div v-if="!data.picks.length" class="card muted">今天沒有符合條件的標的。</div>
      <RouterLink v-for="p in data.picks" :key="p.stock_id" class="card pick" :to="`/details?stock=${p.stock_id}`">
        <div class="row">
          <strong>{{ p.stock_id }} {{ p.name }}</strong>
          <span class="tag">{{ p.kind === "etf" ? "ETF" : "個股" }}</span>
        </div>
        <div class="reason">{{ p.reason }}</div>
        <div class="muted">
          收盤 {{ price(p.close) }}
          <template v-if="p.stop">・停損 {{ price(p.stop) }}（{{ pct(p.stop / p.close - 1) }}）</template>
        </div>
      </RouterLink>
      <p v-if="data.picks.some((p) => p.kind === 'stock')" class="muted">
        個股每檔建議用總資金的 6% 左右（七成 ETF、三成個股最多 5 檔），跌破停損價就賣。
      </p>
    </template>

  </template>

  <h2 class="market">美股</h2>
  <div v-if="!data.us" class="card muted">還沒有美股資料：美股收盤後的更新還沒跑過。</div>
  <template v-else>
    <section class="card light" :class="data.us.on ? 'green' : 'red'">
      <div class="dot" />
      <div>
        <div class="big">{{ data.us.on ? "可以持有 QQQ" : "QQQ 先放現金" }}</div>
        <div class="exp">QQQ 建議 {{ Math.round(data.us.exposure * 10) }} 成</div>
        <div class="sum">{{ data.us.summary }}</div>
        <div class="muted">
          QQQ {{ price(data.us.detail.qqq) }}・200 日線 {{ price(data.us.detail.ma200) }}
          <template v-if="data.us.detail.since">・{{ data.us.detail.since }} 起{{ data.us.on ? "轉強" : "轉弱" }}</template>
        </div>
      </div>
    </section>
    <p class="muted date">
      美股 {{ data.us.date }} 收盤後更新（台灣時間隔天清晨）
      <span v-if="data.us.stale" class="error">・美股資料超過 4 天沒更新，美股的每日更新可能停了</span>
    </p>
  </template>

    <h2>你的持倉</h2>
    <div v-if="data.alerts && data.alerts.length">
      <div v-for="a in data.alerts" :key="a.holding_id" class="card alert">
        <div class="row"><strong>{{ a.stock_id }} {{ a.name }}</strong><span class="sell">該賣了</span></div>
        <div v-for="m in a.messages" :key="m">{{ m }}</div>
        <div class="muted">收盤 {{ price(a.close) }}<template v-if="a.pnl != null">・損益 {{ pct(a.pnl) }}</template></div>
      </div>
    </div>
    <div v-else class="card muted">沒有需要賣的。<RouterLink to="/holdings">編輯持倉</RouterLink></div>
  </template>
</template>

<script setup>
import { onMounted, ref } from "vue";
import Loading from "../components/Loading.vue";
import { api, pct, price } from "../api.js";

const data = ref(null);
const loading = ref(true);
const error = ref("");

async function load() {
  loading.value = true;
  error.value = "";
  try { data.value = await api.get("/today"); } catch (e) { error.value = e.message; }
  loading.value = false;
}
onMounted(load);
</script>

<style scoped>
.light { display: flex; gap: 18px; align-items: center; padding: 22px 18px; }
.dot { width: 64px; height: 64px; border-radius: 50%; flex: none; box-shadow: 0 0 0 6px color-mix(in srgb, currentColor 18%, transparent); background: currentColor; }
.light.green { color: var(--green); } .light.yellow { color: var(--yellow); } .light.red { color: var(--red); }
.big { font-size: 1.7rem; font-weight: 700; }
.exp { font-size: 1.05rem; font-weight: 600; margin-top: 2px; }
.sum { color: var(--text); margin-top: 6px; line-height: 1.5; }
.date { margin: -4px 4px 0; }
.market { font-size: 1.2rem; margin-top: 18px; }
.pick { display: block; color: var(--text); }
.row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.tag { font-size: 0.8rem; color: var(--muted); border: 1px solid var(--line); border-radius: 999px; padding: 1px 8px; }
.reason { margin: 6px 0 4px; line-height: 1.5; }
.alert { border-color: var(--red); }
.sell { color: var(--red); font-weight: 700; }
</style>
