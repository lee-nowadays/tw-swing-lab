<template>
  <div class="mk stockpage" :class="{ 'show-why': more }">
    <form class="find" role="search" @submit.prevent="jump()">
      <StockPicker v-model="q" clear-after label="找股票" placeholder="輸入代號或名稱，例如 2330、台積電" @pick="jump($event)" />
      <NButton type="primary" attr-type="submit" aria-label="看這檔" class="gobtn"><Icon name="search" /></NButton>
    </form>

    <!-- 沒指定股票：自選股一覽 -->
    <template v-if="!id">
      <div class="card">
        <h3>自選股</h3>
        <StaleNote v-if="scr" :date="scr.date" what="選股表" />
        <WatchGroups />
        <template v-if="!watch.loaded" />
        <Loading v-else-if="!scr && !scrErr" />
        <p v-else-if="scrErr" class="error">{{ scrErr }} <NButton size="small" @click="loadSide">再試一次</NButton></p>
        <p v-else-if="!watch.ids.length" class="muted">還沒有自選股。可以從<RouterLink to="/screen?p=strong">選股的強勢股</RouterLink>開始挑。</p>
        <SortTable v-else-if="watchRows.length" :cols="watchCols" :rows="watchRows" :sort="2" sticky :row-key="(r) => r.id" />
        <p v-if="scr && watchRows.length && instLag(fresh, scr.date)" class="muted small">{{ instLag(fresh, scr.date) }}</p>
        <WatchMissing :by-id="scr?.byId" />
      </div>
    </template>

    <template v-else>
      <Loading v-if="loading" />
      <div v-else-if="usId" class="card">個股頁目前只有台股。{{ id }} 是美股，走勢和規則狀態在「我的」→<RouterLink to="/details">策略回測</RouterLink>的美股那一段。</div>
      <div v-else-if="error" class="card error">{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
      <template v-else-if="D">
        <!-- 第一屏只回答「這檔現在怎樣、跟我有什麼關係」（12/22 設計師、分析師、交易員、使用者討論後的共識）；
             其他數字和圖都收在最下面的「看更多」 -->
        <header class="head">
          <h1>{{ D.id }} {{ D.name }}
            <button class="star" :class="{ on: watched }" :aria-label="watched ? `移出「${watch.name}」` : `加入「${watch.name}」`" @click="toggle">{{ watched ? "★" : "☆" }}</button>
            <span v-if="inGroups.length" class="ingroups">在{{ inGroups.map((x) => `「${x}」`).join("") }}</span></h1>
          <p class="quote"><b class="price num">{{ N(lastBar.raw, 2) }}</b>
            <span class="num" :class="cls(M.r1)">{{ S(M.r1, 2) }}%</span>
            <span class="muted">{{ md(D.date) }} 收盤<template v-if="D.ind && D.ind !== '未分類'">・{{ D.ind }}</template></span></p>
        </header>

        <StaleNote :date="D.date" what="這檔的資料" />
        <p v-if="D.attention" class="attn small" :class="{ unknown: D.attention_status === 'unknown' }">{{ D.attention }}</p>

        <div class="summary">
          <!-- 你持有這檔：市值和賺賠大字，股數和均價小字（使用者 12/22：個股頁先看到自己的） -->
          <RouterLink v-if="mine" to="/holdings" class="card mine">
            <span class="muted small">你持有</span>
            <div class="mline"><strong class="num">NT${{ Math.round(mine.value).toLocaleString("zh-TW") }}</strong>
              <span v-if="mine.pnl != null" class="pill num" :class="mine.pnl > 0 ? 'pos' : mine.pnl < 0 ? 'neg' : 'zero'">{{ signedMoney(mine.pnl) }}（{{ S(mine.ret * 100, 1) }}%）</span></div>
            <span class="muted small num">{{ sharesText(mine.shares) }}・均價 {{ N(mine.cost, 2) }}</span>
          </RouterLink>

          <div class="card state">
            <p class="sline"><strong>{{ trend.word }}</strong><span v-if="trend.bits.length">・</span><span v-for="(x, i) in trend.bits" :key="x" class="bit">{{ x }}{{ i < trend.bits.length - 1 ? "・" : "" }}</span></p>
            <p v-if="leveraged" class="muted small">這是兩倍槓桿 ETF：每天重設成追蹤指數的兩倍，漲跌大約是指數的兩倍；盤整來回時會慢慢耗損，長期拿著的報酬不等於指數的兩倍。</p>
            <p v-else-if="inverse" class="muted small">這是反向 ETF：每天重設成追蹤指數的反方向，指數跌它漲；每天重設會耗損，比較適合短期避險，不適合長期拿著。</p>
            <div class="rets" role="list" aria-label="報酬">
              <div v-for="r in rets" :key="r.k" class="ret" role="listitem">
                <span class="muted">{{ r.k }}</span><b class="num" :class="cls(r.v)">{{ r.v == null ? "—" : `${S(r.v, 1)}%` }}</b>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="chead">
            <h3>股價<span class="muted small">（還原，含配息）</span></h3>
            <NButton size="small" secondary @click="lines = !lines"><Icon :name="lines ? 'chart' : 'plus'" /> {{ lines ? "只看 200 日線" : "20、50 日線和成交值" }}</NButton>
          </div>
          <Legend :items="legend" />
          <LineBars :dates="dates" :height="chartH" :series="chartSeries" :tfmt="(v) => N(v, 2)" />
          <LineBars v-if="lines" :dates="dates" :height="100" zero :series="[{ n: '成交值（億）', type: 'bar', c: 'var(--muted)', v: col('to') }]"
            :tfmt="(v) => N(v, 2)" />
        </div>

        <details class="card morebox" @toggle="more = $event.target.open">
          <summary>看更多數字：{{ moreLabel }}</summary>
          <p v-if="metricsOld(D)" class="muted small">漲跌和均線以外的數字是 {{ md(D.screener_date) }} 的，{{ md(D.date) }} 的還沒算好。</p>
          <div class="tiles">
            <div class="tile"><div class="k">離 50 日線</div><div class="v" :class="cls(d50)">{{ pctOr(d50) }}</div>
              <div class="d">200 日線 <span :class="cls(d200)">{{ pctOr(d200) }}</span>・20 日線 <span :class="cls(d20)">{{ pctOr(d20) }}</span></div></div>
            <div class="tile"><div class="k">相對強弱 RS</div><div class="v">{{ N(M.rs, 0) }}</div><div class="d">{{ rsText }}</div></div>
            <div class="tile"><div class="k">波動 / Beta</div><div class="v">{{ N(M.vol, 0) }}% / {{ N(M.beta, 2) }}</div><div class="d">{{ betaText }}</div></div>
            <div class="tile"><div class="k">日均成交值（20 日）</div><div class="v">{{ N(M.to, M.to >= 10 ? 0 : 1) }} 億</div>
              <div v-if="M.vr != null" class="d">今天是均量的 {{ N(M.vr, 1) }} 倍</div></div>
            <div v-if="M.f5 != null" class="tile"><div class="k">外資 / 投信 5 日（億）</div>
              <div class="v"><span :class="cls(M.f5)">{{ S(M.f5, 1) }}</span> / <span :class="cls(M.t5)">{{ S(M.t5, 1) }}</span></div>
              <div class="d">外資{{ streak(M.fs) }}・投信{{ streak(M.ts) }}<template v-if="flowLag">。{{ flowLag }}</template></div></div>
          </div>

          <!-- ETF 成分（估算，使用者 12/23） -->
          <section v-if="etfHold.length" class="sec">
            <h3>前 10 大成分（估算）</h3>
            <p class="muted small">照上市市值前 50 大估算{{ D.id === "00631L" ? "，00631L 每 1 元約等於 2 元的這些股票" : "" }}；實際權重以發行商公布為準。</p>
            <ol class="list">
              <li v-for="h in etfHold.slice(0, 10)" :key="h.id"><RouterLink :to="`/stock/${h.id}`">{{ h.id }} {{ h.name }}</RouterLink>
                <span class="muted num">　{{ N(h.w * 100, 1) }}%</span></li>
            </ol>
          </section>

          <section v-if="!isEtf && D.revenue.length" class="sec">
            <h3>月營收</h3>
            <p class="why">長條是每月營收（億元），下面是年增率。年增連續往上、營收創新高，是基本面在加速。</p>
            <LineBars :dates="revDates" :height="160" zero :xfmt="ymShort" :series="[{ n: '營收（億）', type: 'bar', c: 'var(--c1)', v: D.revenue.map((x) => x.rev) }]"
              :tfmt="(v) => N(v, 2)" />
            <LineBars :dates="revDates" :height="110" zero :xfmt="ymShort" :series="[{ n: '年增 %', type: 'bar', c: (v) => (v >= 0 ? 'var(--up)' : 'var(--down)'), v: D.revenue.map((x) => x.yoy) }]"
              :tfmt="(v) => `${S(v, 1)}%`" />
            <SortTable :cols="revCols" :rows="D.revenue.slice(-6).reverse()" />
          </section>

          <section v-if="!isEtf" class="sec">
            <h3>相對大盤</h3>
            <p class="why">股價除以加權指數（兩邊都不含股息），一年前＝100。往上代表比大盤強。</p>
            <LineBars :dates="dates" :height="180" :refs="[100]" :series="[{ n: '相對大盤', c: 'var(--c1)', v: col('rel') }]" />
          </section>

          <section v-if="D.flows.length" class="sec">
            <h3>法人累計買賣超（億元）</h3>
            <p class="why">從 {{ md(flowDates[0]) }} 起累計。線一路往上＝持續在買。</p>
            <Legend :items="[['外資', 'var(--c1)'], ['投信', 'var(--c2)'], ['自營商', 'var(--c3)']]" />
            <LineBars :dates="flowDates" :height="180" zero :series="[
              { n: '外資', c: 'var(--c1)', v: cum('f') }, { n: '投信', c: 'var(--c2)', v: cum('t') },
              { n: '自營商', c: 'var(--c3)', v: cum('dl') }]" :tfmt="(v) => S(v, 2)" />
          </section>

          <section v-if="!isEtf && D.credit && D.credit.length" class="sec">
            <h3>融資、融券、借券賣出</h3>
            <p class="why">{{ creditLine }}</p>
            <p v-if="crGap" class="why">中間有一段日子沒抓到資料，圖上那段是空的（線斷開），不是融資突然變多或變少。</p>
            <div class="grid2">
              <div><Legend :items="[['融資（張）', 'var(--c1)'], ['融券（張）', 'var(--c2)']]" />
                <Few :dates="crDates" :values="[crCol('m'), crCol('s')]" :names="['融資', '融券']" :fmt="(v) => `${N(v, 0)} 張`" :need="20">
                  <LineBars :dates="crDates" :height="160" :tfmt="(v) => `${N(v, 0)} 張`" :extra="(i) => crExtra(i)"
                    :series="[{ n: '融資', c: 'var(--c1)', v: crCol('m') }, { n: '融券', c: 'var(--c2)', v: crCol('s') }]" /></Few></div>
              <div><Legend :items="[['借券賣出餘額（張）', 'var(--c5)']]" />
                <Few :dates="crDates" :values="[crCol('l')]" :names="['借券賣出']" :fmt="(v) => `${N(v, 0)} 張`" :need="20">
                  <LineBars :dates="crDates" :height="160" :tfmt="(v) => `${N(v, 0)} 張`"
                    :series="[{ n: '借券賣出', c: 'var(--c5)', v: crCol('l') }]" /></Few></div>
            </div>
          </section>

          <section v-if="!isEtf && D.peers?.length" class="sec">
            <h3>同產業比較：{{ D.ind }}</h3>
            <p class="why">同產業日均成交最大的 30 檔，這一檔標底色。<RouterLink :to="{ path: '/screen', query: { ind: D.ind } }">在選股表看同產業</RouterLink></p>
            <SortTable :cols="peerCols" :rows="D.peers" :sort="3" :row-key="(r) => r.id" :row-class="(r) => (r.id === D.id ? 'me' : '')" :limit="peerLimit" />
          </section>
          <p v-else-if="isEtf" class="small"><RouterLink :to="{ path: '/screen', query: { ind: 'ETF', etf: 1 } }">在選股表看其他 ETF</RouterLink></p>

          <section v-if="D.picks.length" class="sec">
            <h3>策略選過這檔</h3>
            <ul class="list">
              <li v-for="p in D.picks" :key="p.date">{{ md(p.date) }}：{{ p.reason }}（收盤 {{ N(p.close, 2) }}，停損 {{ N(p.stop, 2) }}）</li>
            </ul>
          </section>
          <Terms :keys="['Beta', 'RS', '融資', '融券', '借券', '200 日線']" />
        </details>
      </template>
    </template>
  </div>
</template>

<script setup>
import Icon from "../components/Icon.vue";
import { NButton, useMessage } from "naive-ui";
const message = useMessage();
import { computed, onMounted, ref, watch as vwatch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../api.js";
import Loading from "../components/Loading.vue";
import LineBars from "../components/market/LineBars.vue";
import SortTable from "../components/market/SortTable.vue";
import Legend from "../components/market/Legend.js";
import Few from "../components/market/Few.vue";
import { accumText, getFreshness, instLag, pctHead, priorTag } from "../freshness.js";
import { N, S, cls, md } from "../components/market/fmt.js";
import { getScreener, groupsOf, loadWatch, toggleWatch, watch } from "../components/market/data.js";
import Terms from "../components/Terms.vue";
import StaleNote from "../components/StaleNote.vue";
import WatchGroups from "../components/WatchGroups.vue";
import WatchMissing from "../components/market/WatchMissing.vue";
import StockPicker from "../components/StockPicker.vue";
import { ofStock, sharesText, signedMoney } from "../holdings.js";
import { metricsNow, metricsOld } from "../metrics.js";
import { loadSettings, settings } from "../settings.js";
import { codeLike, resolveStock } from "../stocks.js";

const pctOr = (x) => (x == null ? "—" : `${S(x, 1)}%`);
// 「看更多」是這一頁自己的開關（不跟市場頁共用），打開時說明小字也一起出來
const more = ref(false);
const lines = ref(false);
const chartH = ref(typeof window !== "undefined" && window.innerWidth < 600 ? 200 : 260);
const route = useRoute();
const router = useRouter();
const id = computed(() => String(route.params.id || "").toUpperCase());

const q = ref("");
let jumps = 0;
async function jump(hit) {
  const text = hit ? "" : q.value.trim(), my = ++jumps;
  if (!hit && !text) return;
  let down = false;
  const s = hit || await resolveStock(text).catch(() => { down = true; return null; });
  if (my !== jumps) return;
  // 找不到的代號照樣去那一頁（那裡會說找不到）；找不到的名字留在框裡讓人改
  const sid = s?.stock_id || codeLike(text);
  if (!sid) { message.warning(down ? "連不上網站，等一下再試" : `找不到「${text}」，從清單點一檔，或打代號`); return; }
  router.push(`/stock/${sid}`);
  q.value = "";
}
// 你登記的這檔（同代號幾筆合起來）
const held = ref([]);
const mine = computed(() => {
  const rows = held.value.filter((h) => String(h.stock_id).toUpperCase() === String(id.value).toUpperCase());
  if (!rows.length || !D.value) return null;
  const close = lastBar.value?.raw ?? rows[0].close;
  const a = ofStock(rows, close, settings.fee_discount);
  return { ...a, value: a.value ?? 0 };
});

const loading = ref(false);
const error = ref("");
const D = ref(null);
// 美股代號（英文開頭）：不打 /api/stock（後端只有台股），直接說去哪裡看
const usId = computed(() => /^[A-Za-z]/.test(id.value || ""));
async function load() {
  const sid = id.value;
  D.value = null; error.value = ""; loading.value = !!sid && !usId.value;
  if (!loading.value) return;
  // 換下一檔之後才回來的，整個不要：不然上一檔的股價會配到這一檔的持股
  let r = null, err = "";
  try { r = await api.get(`/stock/${encodeURIComponent(sid)}`); } catch (e) { err = `讀不到 ${sid}：${e.message}`; }
  if (sid !== id.value) return;
  D.value = r; error.value = err; loading.value = false;
}
vwatch(id, load);

const fresh = ref(null);
const scr = ref(null);
const scrErr = ref("");
let heldOk = false;
// 選股表和持股：只抓還沒抓到的。換一檔、回到自選股都會再試，不然後端剛好在睡，要離開這一頁才會好
function loadSide() {
  scrErr.value = "";
  if (!scr.value) getScreener().then((s) => (scr.value = s)).catch((e) => (scrErr.value = `讀不到選股表：${e.message}`));
  if (!heldOk) api.get("/holdings").then((r) => { held.value = r; heldOk = true; }).catch(() => {});
}
vwatch(id, loadSide);
onMounted(() => {
  load();
  loadSettings();
  loadWatch().catch(() => {});
  loadSide();
  getFreshness().then((f) => (fresh.value = f)).catch(() => {});
});

const watched = computed(() => watch.ids.includes(id.value));
const inGroups = computed(() => groupsOf(id.value));
const toggle = () => toggleWatch(id.value).catch((e) => message.error(`自選沒存成功：${e.message}`));

const M = computed(() => metricsNow(D.value)); // 選股表還沒更新到今天時，漲跌用這頁的股價算
const lastBar = computed(() => D.value.bars.at(-1));
const dates = computed(() => D.value.bars.map((b) => b.d));
const col = (k) => D.value.bars.map((b) => b[k]);
const flowDates = computed(() => D.value.flows.map((x) => x.d));
const cum = (k) => { let s = 0; return D.value.flows.map((x) => (s += x[k] || 0)); };
const crDates = computed(() => D.value.credit.map((x) => x.d));
const crCol = (k) => D.value.credit.map((x) => x[k]);
const crExtra = (i) => { const x = D.value.credit[i]; return x.mu == null ? "" : `融資使用率 ${N(x.mu, 1)}%`; };
// 資料中間斷掉（後端已經把沒資料的交易日填成空的）
const crGap = computed(() => {
  const c = D.value.credit;
  const first = c.findIndex((x) => x.m != null || x.l != null);
  return first >= 0 && c.slice(first).some((x) => x.m == null && x.l == null);
});
// 5 天變化：後端照日期找「5 個交易日前那一天」，那天沒資料就是「—」，不會往回多數幾筆
const creditLine = computed(() => {
  const c = D.value.credit;
  const a = [...c].reverse().find((x) => x.m != null || x.l != null);
  if (!a) return "還沒有這檔的融資券資料。";
  const g = D.value.credit_chg5;
  const run = D.value.credit_run;
  const d = (k) => (g && g[k] != null ? S(g[k], 0) : "—");
  const ssr = a.m >= 100 && a.s != null ? `，券資比 ${N(a.s / a.m * 100, 1)}%` : "";
  const wait = !g && run != null && run < 6 ? `5 天變化${accumText(run, 6)}。` : "";
  return `${a.d}：融資 ${N(a.m, 0)} 張（5 天 ${d("m")}）、融券 ${N(a.s, 0)} 張${ssr}、借券賣出 ${N(a.l, 0)} 張（5 天 ${d("l")}）。${wait}融資增加、股價不漲是散戶套牢；借券賣出一直加是法人在放空。`;
});
const isEtf = computed(() => D.value?.ind === "ETF");
// 兩倍槓桿 ETF（代號 L 結尾，或名稱有「正2」）
const leveraged = computed(() => isEtf.value && (/L$/i.test(D.value.id) || /正2|正二/.test(D.value.name || "")));
const inverse = computed(() => isEtf.value && (/R$/i.test(D.value.id) || /反1|反一/.test(D.value.name || "")));
// 折疊的標題照實際會出現的段落寫（驗收：標題寫融資券、打開卻沒有）
const moreLabel = computed(() => {
  const d = D.value, x = ["波動"];
  if (etfHold.value.length) x.unshift("成分");
  if (!isEtf.value && d.revenue.length) x.unshift("營收");
  if (d.flows.length) x.push("法人");
  if (!isEtf.value && d.credit?.length) x.push("融資券");
  if (!isEtf.value && d.peers?.length) x.push("同產業");
  return x.join("、");
});
// 報酬四格：1 週、1 個月、3 個月、半年（20／60／120 日寫成一般人說的時間）
const rets = computed(() => [["1 週", M.value.r5], ["1 個月", M.value.r20], ["3 個月", M.value.r60], ["半年", M.value.r120]]
  .map(([k, v]) => ({ k, v })));
// 狀態一行：趨勢、離一年高點、（個股）營收年增、（近 60 天）策略選過
// 離均線多遠：用圖上同一組還原價和均線算（圖和數字要一致）
const dist = (k, fallback) => {
  const b = D.value?.bars?.at(-1);
  return b && b.c != null && b[k] ? (b.c / b[k] - 1) * 100 : fallback;
};
const flowLag = computed(() => instLag(fresh.value, D.value?.screener_date || D.value?.date));
const d20 = computed(() => dist("ma20", M.value.d20));
const d50 = computed(() => dist("ma50", M.value.d50));
const d200 = computed(() => dist("ma200", M.value.d200));
const trend = computed(() => {
  const m = { ...M.value, d50: d50.value, d200: d200.value }, bits = [];
  let word = "還算不出趨勢";
  if (m.d200 != null) {
    word = m.d200 >= 0 && (m.d50 == null || m.d50 >= 0) ? "趨勢向上" : m.d200 < 0 ? "趨勢偏弱" : "上升途中拉回";
    bits.push(`在 200 日線${m.d200 >= 0 ? "上" : "下"} ${N(Math.abs(m.d200), 1)}%`);
  }
  if (m.h52 != null) bits.push(m.h52 > -3 ? "接近一年高點" : `離一年高點 ${N(m.h52, 1)}%`);
  const r = revLatest.value;
  if (!isEtf.value && m.ry != null && r) bits.push(`月營收年增 ${S(m.ry, 1)}%（${m.rvm ? m.rvm % 100 : +r.ym.slice(5, 7)} 月）`);
  const p = D.value?.picks?.[0];
  if (p && D.value.date && (new Date(D.value.date) - new Date(p.date)) / 864e5 <= 60) bits.push(`策略 ${md(p.date)} 選過，停損 ${N(p.stop, 2)}`);
  return { word, bits };
});
const legend = computed(() => (lines.value
  ? [["收盤", "var(--text)"], ["20 日線", "var(--c2)"], ["50 日線", "var(--c1)"], ["200 日線", "var(--c5)"]]
  : [["收盤", "var(--text)"], ["200 日線", "var(--c5)"]]));
const chartSeries = computed(() => [
  { n: "收盤", c: "var(--text)", v: col("c"), sw: 1.6 },
  ...(lines.value ? [{ n: "20 日線", c: "var(--c2)", v: col("ma20"), sw: 1.4 }, { n: "50 日線", c: "var(--c1)", v: col("ma50"), sw: 1.4 }] : []),
  { n: "200 日線", c: "var(--c5)", v: col("ma200"), sw: 1.6 },
]);
const lt = ref(null);
const etfHold = computed(() => lt.value?.etfs?.[D.value?.id]?.holdings || []);
vwatch(() => D.value?.id, (sid) => {
  if (sid === "0050" || sid === "00631L") api.get("/etf-lookthrough").then((r) => { lt.value = r; }).catch(() => {});
});
const revDates = computed(() => D.value.revenue.map((x) => x.ym));
const revLatest = computed(() => D.value.revenue.at(-1));
const ymShort = (s) => (s ? `${s.slice(2, 4)}/${+s.slice(5, 7)}` : "");
const streak = (v) => (!v ? "沒有連續" : v > 0 ? `連買 ${v} 天` : `連賣 ${-v} 天`);
const rsText = computed(() => {
  const v = M.value.rs;
  if (v == null) return "上市不到半年，還算不出來";
  return v >= 90 ? "近半年贏過九成股票" : v >= 70 ? "比七成股票強" : v >= 30 ? "跟大部分股票差不多" : "比七成股票弱";
});
// Beta 要搭配相關係數看：相關係數低（< 0.3），代表這檔漲跌和大盤關係不大，Beta 小不等於抗跌
const betaText = computed(() => {
  const b = M.value.beta, c = M.value.corr;
  if (b == null) return "資料不夠";
  const cc = c == null ? "" : `（和大盤的相關係數 ${N(c, 2)}）`;
  if (c != null && Math.abs(c) < 0.3) return `和大盤關係弱${cc}，漲跌主要看自己，Beta 小不代表抗跌`;
  return `大盤跌 10%，這檔平均約${b >= 0 ? "跌" : "漲"} ${N(Math.abs(b) * 10, 0)}%${cc}`;
});

const revCols = [
  { h: "月份", l: true, g: (r) => r.ym, f: (v) => v },
  { h: "營收（億）", g: (r) => r.rev, f: (v) => N(v, 2) },
  { h: "年增 %", g: (r) => r.yoy, f: (v) => S(v, 1), c: cls },
  { h: "月增 %", g: (r) => r.mom, f: (v) => S(v, 1), c: cls },
];
const peerCols = [
  { h: "股票", l: true, s: true, g: (r) => r.id, f: (v, r) => [[r.id, "muted"], [r.n, ""]], to: (r) => `/stock/${r.id}` },
  { h: "收盤", g: (r) => r.c, f: (v) => N(v, 2) },
  { h: "20 日 %", g: (r) => r.r20, f: (v) => S(v, 1), c: cls },
  { h: "日均成交（億）", g: (r) => r.to, f: (v) => N(v, v >= 10 ? 0 : 1) },
  { h: "60 日 %", g: (r) => r.r60, f: (v) => S(v, 1), c: cls },
  { h: "RS", g: (r) => r.rs, f: (v) => N(v, 0) },
  { h: "距一年高點", g: (r) => r.h52, f: (v) => (v == null ? "—" : `${N(v, 1)}%`) },
  { h: "營收年增 %", g: (r) => r.ry, f: (v, r) => S(v, 1) + (v == null ? "" : priorTag(r)), c: cls },
  { h: "外資 5 日", g: (r) => r.f5, f: (v) => S(v, 2), c: cls },
];

// 先列 12 檔；這一檔排在後面就多列到看得見它
const peerLimit = computed(() => {
  const mine = D.value.peers.find((r) => r.id === D.value.id);
  return mine ? Math.max(12, D.value.peers.filter((r) => (r.to ?? 0) >= (mine.to ?? 0)).length) : 12;
});

const watchRows = computed(() => (scr.value ? watch.ids.map((x) => scr.value.byId.get(x)).filter(Boolean) : []));
const watchCols = computed(() => [
  { h: "", l: true, g: (r) => r.id, f: () => "★", c: () => "on", aria: (r) => `${r.n} 移出自選`,
    click: (r) => toggleWatch(r.id).catch((e) => message.error(`自選沒存成功：${e.message}`)) },
  { h: "股票", l: true, s: true, g: (r) => r.id, f: (v, r) => [[r.n || r.id, "nm"], [r.id, "sid"]], to: (r) => `/stock/${r.id}`, td: "stack" },
  { h: pctHead(scr.value?.date, fresh.value), g: (r) => r.r1, f: (v) => S(v, 2), c: cls },
  ...peerCols.slice(1),
]);
</script>

<style scoped>
.mk .tiles { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); margin-bottom: 4px; }
.find { display: flex; gap: 8px; margin: 4px 0 12px; }
.find .picker { flex: 1; min-width: 0; }
.head h1 { font-size: var(--fs-h1); margin: 4px 0; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.quote { margin: 0 0 10px; display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; }
.price { font-size: var(--fs-display); color: var(--text); font-weight: 700; line-height: 1.1; }
.quote .num:not(.price) { font-size: var(--fs-title); font-weight: 600; }
.quote .muted { font-size: var(--fs-small); }
.ingroups { font-size: var(--fs-micro); font-weight: 400; color: var(--muted); }
.star { border: 0; background: none; font-size: var(--fs-h1); color: var(--muted); padding: 0 4px; cursor: pointer; min-width: 40px; min-height: 40px; }
.star.on { color: var(--warn); }
.small { font-size: var(--fs-small); }
.summary { display: grid; gap: 12px; margin-bottom: 12px; }
.summary > .card { margin: 0; }
@media (min-width: 900px) { .summary:has(.mine) { grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); } }
.mine { display: grid; gap: 4px; color: var(--text); }
.mline { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 10px; }
.mline strong { font-size: var(--fs-h1); }
.state { display: grid; gap: 10px; }
.state p { margin: 0; line-height: 1.5; }
.sline span { color: var(--muted); }
.sline .bit { display: inline-block; }
.summary > * { min-width: 0; }
.rets { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.ret { display: grid; gap: 2px; background: var(--card-2); border-radius: var(--r-inner); padding: 8px 7px; min-width: 0; }
.ret .muted { font-size: var(--fs-micro); }
.ret b { font-size: var(--fs-title); white-space: nowrap; }
.chead { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 2px; }
.chead h3 { margin: 0 !important; }
.chead h3 .small { font-weight: 400; margin-left: 4px; }
.morebox > summary { cursor: pointer; font-weight: 600; font-size: var(--fs-body); min-height: 28px; }
.morebox[open] > summary { margin-bottom: 12px; }
.sec { border-top: 1px solid var(--line); padding-top: 14px; margin-top: 14px; }
.morebox :deep(.terms) { margin: 14px 0 0; }
.sec h3 { margin: 0 0 6px; }
.attn { margin: 4px 0 10px; color: var(--warn, #d29922); }
.attn.unknown { color: var(--muted, #8b949e); }
</style>
