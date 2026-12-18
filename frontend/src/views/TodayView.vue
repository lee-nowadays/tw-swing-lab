<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">讀不到資料：{{ error }} <button @click="load(true)">再試一次</button></div>
  <template v-else>
    <!-- 一句話：今天要不要動 -->
    <header class="verdict">
      <h1>{{ headline }}</h1>
      <p v-if="subline" class="sub">{{ subline }}</p>
      <p class="muted dates">
        台股 {{ data.ready ? shortDate(data.date) : "—" }} 收盤
        <template v-if="data.us">・美股 {{ shortDate(data.us.date) }} 收盤</template>
      </p>
    </header>
    <div v-if="twStale || usStale" class="banner">
      資料停在{{ twStale ? ` 台股 ${shortDate(data.date)}` : "" }}{{ usStale ? ` 美股 ${shortDate(data.us.date)}` : "" }}，每天的更新可能停了，先別照做。
    </div>

    <!-- 要賣 -->
    <template v-if="sells.length">
      <h2>要賣 <span class="count">{{ sells.length }} 檔</span></h2>
      <RouterLink v-for="s in sells" :key="s.key" to="/holdings" class="card row-card">
        <div class="line1">
          <span class="chip sell">賣出</span>
          <strong>{{ s.stock_id }}</strong><span class="name">{{ s.name }}</span>
          <span class="chip mk">{{ s.market === "us" ? "美股" : "台股" }}</span>
        </div>
        <div class="line2">
          <template v-if="s.shares">{{ money(s.shares) }} 股全部</template>
          <div v-if="s.swap" class="swap">再用約 NT${{ money(s.swap) }} 買 0050</div>
        </div>
        <div class="muted">{{ s.why }}</div>
        <div class="muted foot">
          <span>{{ s.when }}</span>
          <span>收盤 {{ price(s.close) }}<template v-if="s.pnl != null">・<span :class="sign(s.pnl)">{{ pct(s.pnl) }}</span></template></span>
        </div>
      </RouterLink>
    </template>

    <!-- 可以買 -->
    <template v-if="buys.length">
      <h2>可以買 <span class="count">{{ buys.length }} 檔・{{ twWhen }}</span></h2>
      <p v-if="sharedReason" class="shared">{{ sharedReason.n }} 檔個股都是：{{ sharedReason.text }}</p>
      <div class="card list">
        <RouterLink v-for="b in buys" :key="b.key" :to="b.to" class="item">
          <div class="line1">
            <span class="chip buy">買進</span>
            <strong>{{ b.stock_id }}</strong><span class="name">{{ b.name }}</span>
            <span class="chip mk">{{ b.market === "us" ? "美股" : b.kind === "etf" ? "ETF" : "個股" }}</span>
          </div>
          <div v-if="!(sharedReason && b.kind === 'stock' && b.market === 'tw')" class="reason">{{ b.reason }}</div>
          <div v-if="size(b)" class="size">{{ size(b) }}</div>
          <div class="muted foot">
            <span v-if="b.market === 'us'">{{ b.when }}</span>
            <span v-if="b.close != null">收盤 {{ price(b.close) }}<template v-if="b.stop">・停損 {{ price(b.stop) }}（{{ pct(b.stop / b.close - 1) }}）</template></span>
          </div>
        </RouterLink>
      </div>
      <p v-if="buys.some((b) => b.kind === 'stock')" class="muted note">
        個股照{{ keptNames }}挑，跟大盤強弱無關。ETF 用總資金七成，個股每檔約 6%、最多 5 檔；跌破停損價或收盤跌破 20 日線就賣。
      </p>
      <label v-if="buys.some((b) => b.market === 'tw')" class="capital">
        <span>本金（選填）</span>
        <input v-model="capital" type="number" inputmode="numeric" min="0" step="10000" placeholder="填了就幫你算股數" />
        <span class="muted">元</span>
      </label>
    </template>

    <p v-if="!sells.length && !buys.length && data.ready" class="card muted">沒有要賣的，也沒有新的買點。</p>

    <!-- 市場狀態：點開看說明 -->
    <h2>市場狀態</h2>
    <div class="card list">
      <div v-for="m in markets" :key="m.key" class="item">
        <button class="mrow" :aria-expanded="open === m.key" @click="open = open === m.key ? '' : m.key">
          <span :class="['dot', m.state]" />
          <span class="mname">{{ m.label }}</span>
          <strong class="mword">{{ m.word }}</strong>
          <template v-if="m.dist != null">
            <DistanceBar :dist="m.dist" :band="m.band" :state="m.state" />
            <span class="num dist">{{ pct(m.dist) }}</span>
          </template>
          <span class="chev" aria-hidden="true">{{ open === m.key ? "▴" : "▾" }}</span>
        </button>
        <div v-if="open === m.key" class="explain">
          <div>{{ m.summary }}</div>
          <div v-if="m.numbers" class="muted">{{ m.numbers }}</div>
        </div>
      </div>
    </div>
    <p class="muted note">藍色可以持有、灰色先不要、琥珀色是快碰到界線（緩衝帶內）。條上中間那條線是 200 日線。</p>
  </template>
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue";
import Loading from "../components/Loading.vue";
import DistanceBar from "../components/DistanceBar.vue";
import { api, getToday, money, pct, price, sign } from "../api.js";
import { twSession, usSession } from "../when.js";

const data = ref(null);
const holdings = ref([]);
const loading = ref(true);
const error = ref("");
const open = ref("");

// 本金：只存在這台裝置；空白就不算股數。ETF 用七成，個股每檔 6%（和規則說明一致）
const capital = ref(localStorage.getItem("capital") || "");
watch(capital, (v) => { if (v && Number(v) > 0) localStorage.setItem("capital", String(v)); else localStorage.removeItem("capital"); });
function size(b) {
  const cap = Number(capital.value);
  if (!(cap > 0) || b.market !== "tw" || !b.close) return "";
  const budget = cap * (b.kind === "etf" ? 0.7 : 0.06);
  const shares = Math.floor(budget / b.close);
  if (shares < 1) return "本金不夠買 1 股";
  if (shares >= 1000) {
    const lots = Math.floor(shares / 1000), odd = shares % 1000;
    return `買 ${lots} 張${odd ? `＋零股 ${odd} 股` : ""}（約 NT$${money(shares * b.close)}）`;
  }
  return `零股 ${money(shares)} 股（約 NT$${money(shares * b.close)}）`;
}

async function load(fresh = false) {
  loading.value = true;
  error.value = "";
  const [t, h] = await Promise.allSettled([getToday(fresh), api.get("/holdings")]);
  if (t.status === "fulfilled") data.value = t.value; else error.value = t.reason.message;
  holdings.value = h.status === "fulfilled" ? h.value : []; // 讀不到持倉只是少了股數
  loading.value = false;
}
onMounted(() => load());

const shortDate = (d) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");
const twStale = computed(() => data.value?.ready && data.value.stale);
const usStale = computed(() => data.value?.us?.stale);
const twWhen = computed(() => (twStale.value ? "資料未更新，先別下單" : `台股 ${twSession(data.value?.date)}`));
const usWhen = computed(() => (usStale.value ? "資料未更新，先別下單" : `美股 ${usSession(data.value?.us?.date)}（台北時間）`));
const keptNames = computed(() => (data.value?.detail?.patterns_kept_names || []).join("、") || "留下來的型態");

const sells = computed(() => {
  const d = data.value;
  if (!d) return [];
  const byId = Object.fromEntries(holdings.value.map((h) => [h.id, h]));
  return (d.alerts || []).map((a) => {
    const shares = byId[a.holding_id]?.shares;
    const us = a.market === "us";
    const swap = a.stock_id === "00631L" && a.messages.some((m) => m.includes("0050")) && shares ? a.close * shares : null;
    return { key: `s${a.holding_id}`, stock_id: a.stock_id, name: a.name, market: us ? "us" : "tw", shares, swap,
      why: a.messages.join("；"), close: a.close, pnl: a.pnl, when: us ? usWhen.value : twWhen.value };
  });
});

const buys = computed(() => {
  const d = data.value;
  if (!d) return [];
  const rows = [];
  const u = d.us;
  // 美股剛轉強而且還沒持有 QQQ：明天要買
  const holdsQqq = holdings.value.some((h) => h.stock_id === "QQQ");
  if (u && u.on && u.detail?.changed && !holdsQqq) {
    rows.push({ key: "us-qqq", stock_id: "QQQ", name: "", market: "us", kind: "etf", reason: u.summary,
      close: u.detail.qqq, stop: null, when: usWhen.value, to: "/details?stock=QQQ" });
  }
  for (const p of d.picks || []) {
    rows.push({ key: `p${p.stock_id}`, stock_id: p.stock_id, name: p.name, market: "tw", kind: p.kind,
      reason: p.reason, close: p.close, stop: p.stop, when: twWhen.value, to: `/details?stock=${p.stock_id}` });
  }
  return rows;
});
// 個股理由都一樣時（通常是同一個型態），寫一次就好，清單短一點
const sharedReason = computed(() => {
  const st = buys.value.filter((b) => b.kind === "stock" && b.market === "tw");
  return st.length > 1 && st.every((b) => b.reason === st[0].reason) ? { n: st.length, text: st[0].reason } : null;
});

const headline = computed(() => {
  const d = data.value;
  if (!d.ready && !d.us) return "還沒有資料";
  if (twStale.value) return "資料沒有更新";
  if (sells.value.length) return `今天有 ${sells.value.length} 檔要賣`;
  if (buys.value.length) return `沒有要賣的，有 ${buys.value.length} 檔可以買`;
  return "今天不用動";
});
const subline = computed(() => {
  if (!data.value.ready) return data.value.message;
  if (twStale.value) return "下面的清單是舊的，先別照著下單";
  if (sells.value.length && buys.value.length) return `另外有 ${buys.value.length} 檔可以買`;
  return "";
});

const markets = computed(() => {
  const d = data.value;
  const out = [];
  if (d.ready) {
    const t = d.detail || {};
    const dist = t.taiex && t.ma_long ? t.taiex / t.ma_long - 1 : null;
    const on = t.etf_target === "00631L";
    out.push({ key: "tw", label: "台股 ETF", word: on ? "拿 00631L" : t.etf_target === "0050" ? "拿 0050" : "先不買",
      state: dist != null && Math.abs(dist) < 0.02 ? "warn" : on ? "on" : "off", dist, band: 0.02, summary: d.summary,
      numbers: t.taiex ? `加權 ${money(t.taiex)}・200 日線 ${money(t.ma_long)}・資料 ${d.date}` : "" });
  } else {
    out.push({ key: "tw", label: "台股 ETF", word: "沒有資料", state: "off", dist: null, summary: d.message });
  }
  if (d.us) {
    const u = d.us.detail || {};
    const band = u.band ?? 0.01;
    out.push({ key: "us", label: "美股 QQQ", word: d.us.on ? "持有" : "放現金",
      state: u.dist != null && Math.abs(u.dist) < band ? "warn" : d.us.on ? "on" : "off", dist: u.dist ?? null, band,
      summary: d.us.summary,
      numbers: `QQQ ${price(u.qqq)}・200 日線 ${price(u.ma200)}${u.since ? `・${u.since} 起${d.us.on ? "轉強" : "轉弱"}` : ""}・資料 ${d.us.date}（台灣時間隔天清晨更新）` });
  } else {
    out.push({ key: "us", label: "美股 QQQ", word: "還沒更新", state: "off", dist: null,
      summary: "美股收盤後的更新還沒跑過（台灣時間清晨）。" });
  }
  return out;
});
</script>

<style scoped>
.verdict { padding: 8px 4px 4px; }
.verdict h1 { font-size: 1.45rem; line-height: 1.3; margin: 0; }
.verdict .sub { margin: 4px 0 0; font-size: 1.05rem; color: var(--text); }
.dates { margin: 6px 0 4px; }
.row-card { display: block; color: var(--text); }
.line1 { display: flex; align-items: center; gap: 8px; min-width: 0; }
.line1 strong { font-size: 1.05rem; }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 1; }
.chip.mk { margin-left: auto; }
.line2 { margin: 8px 0 2px; font-size: 1.05rem; font-weight: 600; }
.swap { font-size: 0.95rem; margin-top: 2px; color: var(--on); }
.foot { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-top: 6px; font-size: 0.85rem; }
.list { padding: 0 16px; }
.item { display: block; color: var(--text); padding: 14px 0; border-bottom: 1px solid var(--line); }
.item:last-child { border-bottom: 0; }
.reason { margin: 6px 0 0; line-height: 1.45; font-size: 0.95rem; }
.shared { margin: -2px 4px 8px; font-size: 0.92rem; line-height: 1.45; }
.item .foot { margin-top: 4px; }
.note { margin: -4px 4px 0; line-height: 1.5; font-size: 0.82rem; }
.mrow { display: flex; align-items: center; gap: 10px; width: 100%; border: 0; background: none; padding: 0; text-align: left; min-height: 24px; }
.mname { color: var(--muted); font-size: 0.9rem; white-space: nowrap; }
.mword { flex: 1; white-space: nowrap; }
.dist { width: 52px; text-align: right; font-size: 0.85rem; color: var(--muted); }
.chev { color: var(--muted); font-size: 0.8rem; }
.explain { margin: 10px 0 0 20px; line-height: 1.55; font-size: 0.92rem; }
.explain .muted { margin-top: 4px; font-size: 0.82rem; }
.size { margin-top: 6px; font-weight: 600; }
.capital { display: flex; align-items: center; gap: 8px; margin: 10px 4px 0; font-size: 0.9rem; }
.capital input { flex: 1; min-width: 0; max-width: 200px; }
</style>
