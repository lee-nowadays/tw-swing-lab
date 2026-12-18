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
    <div v-for="b in banners" :key="b" class="banner">{{ b }}</div>
    <details v-if="notes.length" class="card notes">
      <summary class="muted">這次更新有 {{ notes.length }} 項資料沒抓到</summary>
      <ul class="muted"><li v-for="n in notes" :key="n">{{ n }}</li></ul>
    </details>

    <!-- 要賣 -->
    <template v-if="sells.length">
      <h2>要賣 <span class="count">{{ sells.length }} 檔</span></h2>
      <div v-for="s in sells" :key="s.key" class="card row-card">
        <div class="line1">
          <span class="chip sell">賣出</span>
          <strong>{{ s.stock_id }}</strong><span class="name">{{ s.name }}</span>
          <span class="chip mk">{{ s.market === "us" ? "美股" : "台股" }}</span>
        </div>
        <div class="line2">
          <template v-if="s.shares">全部 {{ money(s.shares) }} 股都賣</template>
          <div v-if="s.swapTo" class="swap">賣完用這筆錢買 {{ s.swapTo }}<template v-if="s.swapShares">，約 {{ money(s.swapShares) }} 股</template><template v-if="s.swap">（約 NT${{ money(s.swap) }}）</template>，一次買回不分批</div>
        </div>
        <div class="muted">{{ s.why }}</div>
        <div class="muted foot">
          <span>{{ s.when }}・限價掛比現價低一點，確保賣掉</span>
          <span>收盤 {{ price(s.close) }}<template v-if="s.pnl != null">・<span :class="sign(s.pnl)">{{ pct(s.pnl) }}</span></template></span>
        </div>
        <div v-if="!sellForm[s.key]" class="acts">
          <button class="primary" @click="openSell(s)">我賣了</button>
          <span class="muted">賣掉後按，記下成交價和賺賠</span>
        </div>
        <form v-else class="sellform" @submit.prevent="markSold(s)">
          <label>賣了幾股<input v-model.number="sellForm[s.key].shares" type="number" inputmode="numeric" min="1" :max="s.shares" required /></label>
          <label>成交價<input v-model.number="sellForm[s.key].price" type="number" inputmode="decimal" step="0.01" min="0" required /></label>
          <button class="primary" type="submit" :disabled="busy">記下來</button>
          <button type="button" @click="sellForm = Object.fromEntries(Object.entries(sellForm).filter(([k]) => k !== s.key))">取消</button>
          <span class="muted full">只賣一部分也可以，剩下的會留在持倉。</span>
        </form>
      </div>
    </template>

    <!-- 要買 -->
    <template v-if="buys.length">
      <h2>要買 <span class="count">{{ buys.length }} 檔</span></h2>
      <p v-if="sharedReason" class="shared">{{ sharedReason.n }} 檔個股都是：{{ sharedReason.text }}</p>
      <div class="card list">
        <div v-for="b in buys" :key="b.key" class="item">
          <RouterLink :to="b.to" class="line1">
            <span class="chip buy">買進</span>
            <strong>{{ b.stock_id }}</strong><span class="name">{{ b.name }}</span>
            <span class="chip mk">{{ b.market === "us" ? "美股" : b.kind === "etf" ? "ETF" : "個股" }}</span>
          </RouterLink>
          <div v-if="!(sharedReason && b.kind === 'stock' && b.market === 'tw')" class="reason">{{ b.reason }}</div>
          <div v-if="b.warn" class="caution">{{ b.warn }}</div>
          <div v-if="b.batch" class="muted batch">{{ b.batch }}</div>
          <div v-if="size(b)" class="size">{{ size(b) }}</div>
          <div class="muted foot">
            <span>{{ b.when }}・限價填 {{ price(b.close) }}（收盤價），沒成交就隔天再看</span>
            <span v-if="b.stop">停損 {{ price(b.stop) }}（{{ pct(b.stop / b.close - 1) }}）</span>
          </div>
          <div class="acts">
            <button @click="markBought(b)">我買了</button>
            <span class="muted">按了帶到持倉，股數和停損先幫你填好</span>
          </div>
        </div>
      </div>
      <p v-if="extraPicks.length" class="muted note">
        另外 {{ extraPicks.length }} 檔也符合（{{ extraPicks.map((p) => p.stock_id).join("、") }}），但個股最多同時拿 5 檔，先不買。
      </p>
    </template>
    <p v-else-if="slotsLeft === 0 && pickedStocks.length" class="muted note">個股已經有 5 檔，滿了，今天列出的先不買。</p>

    <p v-if="coreWait" class="card muted">
      {{ coreWait.target }} 分 4 週買：已經買了約 NT${{ money(coreWait.heldValue) }}，下一批 {{ shortDate(coreWait.next) }} 起再買。
    </p>
    <p v-if="!sells.length && !buys.length && data.ready && !coreWait" class="card muted">
      {{ holdings.length ? "沒有要賣的，也沒有要買的。照舊拿著就好。" : "沒有要賣的。填下面的本金，網站會算出現在該買多少。" }}
    </p>

    <!-- 我的錢 -->
    <h2>我的錢</h2>
    <div class="card money">
      <label class="capital">
        <span>台股本金</span>
        <input v-model="capital" type="number" inputmode="numeric" min="0" step="10000" placeholder="打算放台股的全部錢" />
        <span class="muted">元</span>
      </label>
      <label class="capital">
        <span>美股本金</span>
        <input v-model="usCapital" type="number" inputmode="decimal" min="0" step="100" placeholder="選填" />
        <span class="muted">美元</span>
      </label>
      <label class="check"><input v-model="stage" type="checkbox" /> 核心 ETF 分 4 週買（每週買四分之一）</label>
      <p v-if="twLeft" class="muted plan">{{ twLeft }}</p>
      <p v-if="usLeft" class="muted plan">{{ usLeft }}</p>
      <p class="muted plan">台股的錢：核心 ETF 七成；個股每檔約 6%，最多 5 檔。股數已經扣掉手續費。本金存在網站上，換手機也一樣。</p>
      <label class="capital">
        <span>手續費折扣</span>
        <input v-model="feeDiscount" type="number" inputmode="decimal" min="0.1" max="1" step="0.05" />
        <span class="muted">例如 6 折填 0.6</span>
      </label>
      <p v-if="settings.error" class="muted plan">本金暫時存不到網站上（{{ settings.error }}），先存在這台裝置。</p>
      <div v-if="exposure" class="riskbox">
        <strong>風險總覽（台股）</strong>
        <p class="plan">手上市值約 NT${{ money(exposure.value) }}，等於押了 NT${{ money(exposure.beta) }} 的大盤（00631L 算兩倍）<template v-if="exposure.ratio">，是本金的 {{ (exposure.ratio * 100).toFixed(0) }}%</template>。</p>
        <p class="plan">加權指數如果再跌 10%，帳面大約少 NT${{ money(exposure.beta * 0.1) }}；跌 30% 大約少 NT${{ money(exposure.beta * 0.3) }}。</p>
        <p class="plan">還沒賣的 <span :class="sign(exposure.unreal)">{{ exposure.unreal >= 0 ? "賺" : "賠" }} NT${{ money(Math.abs(exposure.unreal)) }}</span>；已經賣掉的合計 <span :class="sign(exposure.realized)">{{ exposure.realized >= 0 ? "賺" : "賠" }} NT${{ money(Math.abs(exposure.realized)) }}</span>（已扣費用）。</p>
      </div>
      <p class="caution plan">{{ risk }}</p>
    </div>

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
    <p class="muted note">藍色＝拿 00631L／持有 QQQ，灰色＝拿 0050／QQQ 放現金，琥珀色＝在界線附近，還沒換。條上中間那條線是 200 日線。</p>

    <!-- 說明 -->
    <details class="card help">
      <summary>第一次下單要準備什麼？</summary>
      <ul>
        <li>要先開<b>證券戶</b>（在券商開，例如用手機 App 開戶）和<b>交割戶</b>（綁定的銀行帳戶，買股票的錢從這裡扣）。開好通常要幾天。</li>
        <li>在券商 App 下單時選：<b>現股</b>（不要選融資、融券）、<b>限價</b>、<b>ROD</b>（當天有效）。</li>
        <li>1,000 股以上用「整股」下單；不到 1,000 股的部分用「零股」另外下一張單。例如「買 2 張＋零股 692 股」就是兩張單。</li>
        <li>美股 QQQ 要另外開複委託或美股券商帳戶，是選做的，沒有也沒關係。</li>
      </ul>
    </details>
    <details class="card help">
      <summary>怎麼下單？</summary>
      <ul>
        <li>買賣訊號都用收盤價算，<b>隔天開盤才下單</b>。台股 8:30 起就能先掛單。</li>
        <li>不到 1,000 股是零股，只能掛限價單：盤中零股 9:00 到 13:30，也可以用盤後零股 13:40 到 14:30。</li>
        <li><b>買</b>：限價填卡片上的收盤價。開盤比它高就不會成交，沒成交就隔天再看，不用追高。開盤已經低於停損價的那一檔，不要買。</li>
        <li><b>賣</b>：要確保賣掉，限價掛比當時價格低一點（例如低 1% 到 2%），成交時還是照市場價成交。</li>
        <li>停損是看「收盤價」：收盤跌破，網站隔天提醒你賣。隔天開盤如果跳空大跌，實際虧的會比停損價多。要不要在券商另外設觸價單（價格到了自動送出的單），由你決定。</li>
        <li>買到後按「我買了」登記，網站才會在該賣的時候提醒你，也會扣掉已經買的；全部賣掉後按「我賣了」。</li>
        <li>美股 QQQ 要用複委託或美股券商帳戶買，開盤是台北時間晚上。</li>
      </ul>
    </details>
    <details class="card help">
      <summary>看不懂的詞</summary>
      <dl>
        <dt>加權指數</dt><dd>台灣上市股票整體的指數，可以想成「台股大盤」。</dd>
        <dt>核心 ETF</dt><dd>台股的錢裡固定的七成，放在 0050 或 00631L，長期跟著大盤。</dd>
        <dt>200 日線</dt><dd>過去 200 個交易日（大約一年）收盤價的平均。指數在它上面，通常代表長期往上。</dd>
        <dt>緩衝帶</dt><dd>離 200 日線台股 2%、美股 1% 以內，訊號先不換，避免來回買賣。</dd>
        <dt>20 日線</dt><dd>過去 20 個交易日（大約一個月）的平均價。個股收盤跌破就賣。</dd>
        <dt>0050</dt><dd>元大台灣50，一次買進台灣市值最大的 50 家公司。</dd>
        <dt>00631L</dt><dd>元大台灣50正2，每天漲跌約是 0050 的兩倍（兩倍槓桿）。賺得快也虧得快，一天跌 20% 發生過；連續上下震盪時還會慢慢虧損。</dd>
        <dt>QQQ</dt><dd>追蹤美國那斯達克 100 指數的 ETF，主要是大型科技股。</dd>
        <dt>停損價</dt><dd>收盤跌到這裡就賣，用來限制一檔大約虧多少。隔天跳空大跌時，實際會虧得更多。</dd>
        <dt>張、零股</dt><dd>1 張＝1,000 股；不到 1,000 股叫零股。</dd>
        <dt>複委託</dt><dd>透過台灣的券商買美國股票。</dd>
        <dt>觸價單</dt><dd>先設好價格，市場價格碰到時券商才自動送出的單。</dd>
        <dt>限價單</dt><dd>自己定最高願意出的價錢，市場價比它高就不會成交。</dd>
        <dt>月營收新高</dt><dd>公司最新一個月的營收創新高。網站挑這種股票當個股候選。</dd>
      </dl>
    </details>
  </template>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import DistanceBar from "../components/DistanceBar.vue";
import { api, getToday, money, pct, price, sign } from "../api.js";
import { addDays, todayTaipei, twSession, usSession } from "../when.js";
import { FEE_RATE, loadSettings, settings, sharesFor } from "../settings.js";

const ETFS = new Set(["0050", "00631L"]);
const ETF_NAMES = { "0050": "元大台灣50", "00631L": "元大台灣50正2" };
const QQQ_FAMILY = new Set(["QQQ", "QLD", "TQQQ"]);
const MAX_STOCKS = 5;

const router = useRouter();
const data = ref(null);
const holdings = ref([]);
const loading = ref(true);
const error = ref("");
const open = ref("");
const busy = ref(false);
const trades = ref([]);
const sellForm = ref({}); // 每張賣出卡片自己的「賣了幾股、多少錢」

// 本金、分批、換股紀錄：存在網站上（settings.js），換裝置也一樣
const field = (k) => computed({ get: () => settings[k] ?? "", set: (v) => { settings[k] = v === "" || v == null ? null : Number(v); } });
const capital = field("capital");
const usCapital = field("capital_us");
const feeDiscount = field("fee_discount");
const stage = computed({ get: () => settings.stage4 !== false, set: (v) => { settings.stage4 = !!v; } });
// 0050 和 00631L 互換：按「我賣了」時記下賣了多少錢，買回時一次買足，不分批
const swap = computed({ get: () => settings.core_swap, set: (v) => { settings.core_swap = v; } });
const cap = computed(() => Number(capital.value) || 0);
const usCap = computed(() => Number(usCapital.value) || 0);

async function load(fresh = false) {
  loading.value = true;
  error.value = "";
  const [t, h, tr] = await Promise.allSettled([getToday(fresh), api.get("/holdings"), api.get("/trades"), loadSettings()]);
  trades.value = tr.status === "fulfilled" ? tr.value : [];
  if (t.status === "fulfilled") data.value = t.value; else error.value = t.reason.message;
  // 讀不到持倉時不能當成空手，不然會叫人把已經買的再買一次
  if (h.status === "fulfilled") holdings.value = h.value;
  else if (!error.value) error.value = `讀不到你的持倉（${h.reason.message}），先別照著買`;
  loadedAt = Date.now();
  loading.value = false;
}
// 手機分頁常常開著好幾天：回到這頁時超過 30 分鐘就重抓，過期警告才會跟著更新
let loadedAt = 0;
function onVisible() { if (document.visibilityState === "visible" && Date.now() - loadedAt > 30 * 60_000) load(true); }
onMounted(() => { load(); document.addEventListener("visibilitychange", onVisible); });
onUnmounted(() => document.removeEventListener("visibilitychange", onVisible));

const shortDate = (d) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");
const cal = computed(() => data.value?.calendar || {});
const twFailed = computed(() => data.value?.health?.failed_at);
const usFailed = computed(() => data.value?.us?.health?.failed_at);
const twStale = computed(() => !!(data.value?.ready && (data.value.stale || twFailed.value)));
const usStale = computed(() => !!(data.value?.us && (data.value.us.stale || usFailed.value)));
const twWhen = computed(() => (twStale.value ? "資料未更新，先別買" : `台股 ${twSession(data.value?.date, cal.value.tw_holidays)}`));
const usWhen = computed(() => (usStale.value ? "資料未更新，先別買" : `美股 ${usSession(data.value?.us?.date, cal.value.us_holidays)}（台北時間）`));
// 賣出訊號在舊資料上已經成立，就算更新停了也照樣賣
const twSellWhen = computed(() => (twStale.value ? "資料停在舊的那天，但該賣的照樣賣，下一個交易日開盤" : `台股 ${twSession(data.value?.date, cal.value.tw_holidays)}`));
const usSellWhen = computed(() => (usStale.value ? "資料停在舊的那天，但該賣的照樣賣，下一個交易日開盤" : usWhen.value));

const timeOf = (iso) => new Date(iso).toLocaleString("zh-TW", { timeZone: "Asia/Taipei", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
const banners = computed(() => {
  const d = data.value;
  const out = [];
  if (d?.ready && (d.stale || twFailed.value)) {
    out.push(`台股${twFailed.value ? `每天的更新沒跑完（${timeOf(twFailed.value)}）` : "每天的更新好像停了"}：現在看到的是 ${shortDate(d.date)} 收盤的資料，最新應該是 ${shortDate(d.expected)}。要買的先等；已經該賣的照樣賣。晚上 8 點以後再打開看看。${cal.value.tw_known === false ? "（網站還不知道今年的國定假日，如果剛好放假就不用管這段。）" : ""}`);
  }
  const u = d?.us;
  if (u && (u.stale || usFailed.value)) {
    out.push(`美股${usFailed.value ? `的更新沒跑完（${timeOf(usFailed.value)}）` : "的更新好像停了"}：現在看到的是 ${shortDate(u.date)} 收盤的資料，最新應該是 ${shortDate(u.expected)}。要買的先等；已經該賣的照樣賣。早上 7 點以後再打開看看。`);
  }
  return out;
});
const notes = computed(() => [...(data.value?.health?.notes || []), ...(data.value?.us?.health?.notes || [])]);

// ---------- 持倉 ----------
const twHold = computed(() => holdings.value.filter((h) => h.market !== "us"));
const usHold = computed(() => holdings.value.filter((h) => h.market === "us"));
const heldStockIds = computed(() => new Set(twHold.value.filter((h) => !ETFS.has(h.stock_id)).map((h) => h.stock_id)));
// 今天要賣掉的個股不佔名額（回測也是同一天空出位置）
const sellingIds = computed(() => new Set((data.value?.alerts || []).map((a) => a.stock_id)));
const heldStockCount = computed(() => [...heldStockIds.value].filter((id) => !sellingIds.value.has(id)).length);
const slotsLeft = computed(() => Math.max(0, MAX_STOCKS - heldStockCount.value));
// 用買進成本算「已經投入多少」：賠掉的錢不會被當成還能再買，不會越跌越加碼
const costOf = (h) => h.shares * (h.cost ?? h.close ?? 0);
const sum = (xs) => xs.reduce((a, b) => a + b, 0);

// ---------- 要賣 ----------
const sells = computed(() => {
  const d = data.value;
  if (!d) return [];
  const byId = Object.fromEntries(holdings.value.map((h) => [h.id, h]));
  return (d.alerts || []).map((a) => {
    const shares = byId[a.holding_id]?.shares;
    const us = a.market === "us";
    const swapTo = ["0050", "00631L"].find((t) => t !== a.stock_id && ETFS.has(a.stock_id) && a.messages.some((m) => m.includes(`換成 ${t}`))) || null;
    // 換股能用的錢：賣出金額扣掉手續費和證交稅（ETF 0.1%）
    const amount = swapTo && shares ? a.close * shares * (1 - FEE_RATE * (settings.fee_discount || 1) - 0.001) : null;
    const toPx = d.core?.prices?.[swapTo];
    return { key: `s${a.holding_id}`, holding_id: a.holding_id, stock_id: a.stock_id, name: a.name, cost: byId[a.holding_id]?.cost,
      market: us ? "us" : "tw", shares, swapTo, swap: amount, swapShares: amount && toPx ? Math.floor(amount / toPx) : null,
      why: a.messages.join("；"), close: a.close, pnl: a.pnl, when: us ? usSellWhen.value : twSellWhen.value };
  });
});

// ---------- 核心 ETF：現在應該拿哪一檔、還差多少 ----------
const core = computed(() => {
  const d = data.value;
  const target = d?.core?.target;
  const px = d?.core?.prices?.[target];
  if (!d?.ready || !target || !px) return null;
  if (twHold.value.some((h) => ETFS.has(h.stock_id) && h.stock_id !== target)) return null; // 要先換，「要賣」那邊會說
  const held = twHold.value.filter((h) => h.stock_id === target);
  // 剛換股：把賣掉的錢一次買回，不分批（回測也是一次換完）
  const sw = swap.value;
  if (sw && sw.to === target) {
    const since = sum(held.filter((h) => (h.bought_on || "") >= sw.day).map(costOf));
    const left = sw.amount - since;
    if (left > sw.amount * 0.05) return { mode: "buy", target, px, shares: sharesFor(left, px), batch: `換股不分批：用賣掉的錢一次買回（約 NT$${money(left)}）` };
  }
  if (!(cap.value > 0)) return held.length ? null : { mode: "buy", target, px, shares: null, batch: "" };
  const goal = cap.value * 0.7;
  const heldValue = sum(held.map(costOf));
  const gap = goal - heldValue;
  if (gap < goal * 0.05) return null; // 已經買足七成
  if (!stage.value) return { mode: "buy", target, px, shares: sharesFor(gap, px), batch: "一次買足台股本金的七成" };
  const lastBuy = held.map((h) => h.bought_on).filter(Boolean).sort().at(-1);
  if (lastBuy && lastBuy > addDays(todayTaipei(), -7)) return { mode: "wait", target, heldValue, next: addDays(lastBuy, 7) };
  const k = Math.min(4, Math.floor(heldValue / (goal / 4) + 0.5) + 1);
  return { mode: "buy", target, px, shares: sharesFor(Math.min(gap, goal / 4), px), batch: `分 4 週買的第 ${k} 批（每批約 NT$${money(goal / 4)}）。分批平均每年少賺約 1.5%，但可以避免剛好全部買在最高點；之後的大跌一樣會跌到。` };
});
const coreWait = computed(() => (core.value?.mode === "wait" ? core.value : null));

// 換股買完了、或規則又換回去了，就把記錄清掉
watch([core, () => data.value?.core?.target], ([c, t]) => {
  if (swap.value && t && (swap.value.to !== t || !c || !c.batch?.startsWith("換股"))) swap.value = null;
});

// ---------- 要買 ----------
const pickedStocks = computed(() => (data.value?.picks || []).filter((p) => p.kind === "stock" && !heldStockIds.value.has(p.stock_id)));
const extraPicks = computed(() => pickedStocks.value.slice(slotsLeft.value));

const buys = computed(() => {
  const d = data.value;
  if (!d) return [];
  const rows = [];
  const c = core.value;
  if (c && c.mode === "buy") {
    rows.push({ key: "core", stock_id: c.target, name: ETF_NAMES[c.target], market: "tw", kind: "etf",
      reason: c.target === "0050"
        ? "核心 ETF，佔台股的錢七成。加權指數在 200 日線下，規則是拿 0050，等站上 200 日線上 2% 再換 00631L。"
        : "核心 ETF，佔台股的錢七成。加權指數在 200 日線上，規則是拿 00631L，跌破 200 日線下 2% 再換回 0050。",
      warn: c.target === "00631L" ? "00631L 是兩倍槓桿：漲跌大約是 0050 的兩倍，一天跌 20% 發生過。不想承受這麼大的起伏，可以改買 0050（賺的也會比較少）。" : "",
      batch: c.batch, close: c.px, stop: null, shares: c.shares, when: twWhen.value, to: `/details?stock=${c.target}` });
  }
  // 美股：狀態是持有、手上還沒有 QQQ 就要買（不只轉強那一天）
  const u = d.us;
  const holdsQqq = usHold.value.some((h) => QQQ_FAMILY.has(h.stock_id));
  if (u && u.on && !holdsQqq && u.detail?.qqq) {
    const px = u.detail.qqq;
    rows.push({ key: "us-qqq", stock_id: "QQQ", name: "那斯達克 100", market: "us", kind: "etf",
      reason: u.detail.changed ? u.summary : "QQQ 在 200 日線上，規則是持有 QQQ，你手上還沒有。",
      optional: !(usCap.value > 0),
      close: px, stop: null, shares: usCap.value > 0 ? Math.floor(Math.max(0, usCap.value - sum(usHold.value.map(costOf))) / px) : null,
      when: usWhen.value, to: "/details?stock=QQQ" });
  }
  for (const p of pickedStocks.value.slice(0, slotsLeft.value)) {
    rows.push({ key: `p${p.stock_id}`, stock_id: p.stock_id, name: p.name, market: "tw", kind: "stock",
      reason: p.reason, close: p.close, stop: p.stop, shares: cap.value > 0 && p.close ? sharesFor(cap.value * 0.06, p.close) : null,
      when: twWhen.value, to: `/details?stock=${p.stock_id}` });
  }
  return rows;
});
// 個股理由都一樣時（通常是同一個型態），寫一次就好，清單短一點
const sharedReason = computed(() => {
  const st = buys.value.filter((b) => b.kind === "stock" && b.market === "tw");
  return st.length > 1 && st.every((b) => b.reason === st[0].reason) ? { n: st.length, text: st[0].reason } : null;
});

function size(b) {
  if (b.shares == null) return b.market === "us" ? "選做：要先有複委託或美股帳戶。填下面的美股本金才算得出股數。" : "先在下面填台股本金，才算得出要買多少。";
  if (b.shares < 1) return "本金不夠買 1 股";
  if (b.market === "us") return `買 ${money(b.shares)} 股（約 US$${money(b.shares * b.close)}）`;
  if (b.shares >= 1000) {
    const lots = Math.floor(b.shares / 1000), odd = b.shares % 1000;
    return `買 ${lots} 張${odd ? `＋零股 ${odd} 股` : ""}（約 NT$${money(b.shares * b.close)}）`;
  }
  return `零股 ${money(b.shares)} 股（約 NT$${money(b.shares * b.close)}）`;
}

// ---------- 剩下多少錢 ----------
const twLeft = computed(() => {
  if (!(cap.value > 0)) return "";
  const invested = sum(twHold.value.map(costOf));
  const now = sum(buys.value.filter((b) => b.market === "tw" && b.shares > 0).map((b) => b.shares * b.close));
  const left = cap.value - invested - now;
  if (left < 0) return `台股：已經買進約 NT$${money(invested)}（照買進成本算），加上這次要買的，超過本金約 NT$${money(-left)}。超過的部分先不要買。`;
  return `台股：已經買進約 NT$${money(invested)}（照買進成本算），這次要買約 NT$${money(now)}，剩約 NT$${money(left)} 先放著，等有新的個股候選${stage.value ? "和核心 ETF 下一批" : ""}再用。`;
});
const usLeft = computed(() => {
  if (!(usCap.value > 0)) return "";
  const invested = sum(usHold.value.map(costOf));
  const now = sum(buys.value.filter((b) => b.market === "us" && b.shares > 0).map((b) => b.shares * b.close));
  const left = usCap.value - invested - now;
  if (left < 0) return `美股：已經買進約 US$${money(invested)}，超過美股本金約 US$${money(-left)}。`;
  return `美股：已經買進約 US$${money(invested)}，這次要買約 US$${money(now)}，剩約 US$${money(left)} 放現金。`;
});
// 風險總覽：手上的台股等於押了多少加權指數（00631L 算兩倍）
const exposure = computed(() => {
  const rows = twHold.value.filter((h) => h.close);
  if (!rows.length) return null;
  const value = sum(rows.map((h) => h.shares * h.close));
  const beta = sum(rows.map((h) => h.shares * h.close * (h.stock_id === "00631L" ? 2 : 1)));
  const unreal = sum(rows.filter((h) => h.cost).map((h) => (h.close - h.cost) * h.shares));
  const realized = sum(trades.value.filter((t) => t.market !== "us" && t.pnl != null).map((t) => t.pnl));
  return { value, beta, unreal, realized, ratio: cap.value > 0 ? beta / cap.value : null };
});
const risk = computed(() => (cap.value > 0
  ? `先想清楚：回測裡最大跌幅約 35%，今年 9 月到 12 月核心 ETF 這塊跌了約四成。以台股本金 NT$${money(cap.value)} 來說，帳面一度少掉 NT$${money(cap.value * 0.35)} 以上是可能的。`
  : "先想清楚：回測裡最大跌幅約 35%，今年 9 月到 12 月核心 ETF 這塊跌了約四成。只放跌掉也不會影響生活的錢。"));

// ---------- 按鈕 ----------
function markBought(b) {
  router.push({ path: "/holdings", query: { add: b.stock_id, shares: b.shares > 0 ? b.shares : undefined,
    cost: b.close ?? undefined, stop: b.stop ?? undefined } });
}
function openSell(s) {
  sellForm.value = { ...sellForm.value, [s.key]: { shares: s.shares, price: s.close } };
}
async function markSold(s) {
  const f = sellForm.value[s.key];
  if (!(f?.shares > 0) || !(f?.price > 0)) { alert("填賣了幾股和成交價"); return; }
  busy.value = true;
  try {
    const r = await api.post(`/holdings/${s.holding_id}/sell`, { shares: Number(f.shares), price: Number(f.price) });
    if (s.swapTo) {
      const day = todayTaipei();
      const got = Number(f.shares) * Number(f.price) * (1 - FEE_RATE * (settings.fee_discount || 1) - 0.001);
      const prev = swap.value && swap.value.to === s.swapTo && swap.value.day === day ? swap.value.amount : 0;
      swap.value = { to: s.swapTo, amount: prev + got, day };
    }
    // 賺賠（已扣手續費和稅）算進本金，之後的七成、6% 才會照你現在真的有的錢算（回測也是這樣滾）
    const capRef = r.market === "us" ? usCapital : capital;
    const unit = r.market === "us" ? "US$" : "NT$";
    if (r.pnl && Number(capRef.value) > 0 && confirm(`這筆${r.pnl < 0 ? "賠" : "賺"}了 ${unit}${money(Math.abs(r.pnl))}${r.market === "us" ? "" : "（已扣手續費和證交稅）"}。要把${r.market === "us" ? "美股" : "台股"}本金改成 ${unit}${money(Number(capRef.value) + r.pnl)} 嗎？`)) {
      capRef.value = Math.round(Number(capRef.value) + r.pnl);
    }
    const { [s.key]: _, ...rest } = sellForm.value;
    sellForm.value = rest;
    await load(true);
  } catch (e) { alert(`沒記成功：${e.message}`); }
  busy.value = false;
}

const headline = computed(() => {
  const d = data.value;
  if (!d.ready && !d.us) return "還沒有資料";
  if (twStale.value) return "資料沒有更新";
  const n = sells.value.length + buys.value.filter((b) => !b.optional).length;
  return n ? `今天要做 ${n} 件事` : "今天不用動";
});
const subline = computed(() => {
  if (!data.value.ready) return data.value.message;
  if (twStale.value) return "下面的清單是舊的，先別照著下單";
  const parts = [];
  if (sells.value.length) parts.push(`賣 ${sells.value.length} 檔`);
  const must = buys.value.filter((b) => !b.optional).length;
  if (must) parts.push(`買 ${must} 檔`);
  return parts.join("、");
});

const markets = computed(() => {
  const d = data.value;
  const out = [];
  if (d.ready) {
    const t = d.detail || {};
    const dist = t.taiex && t.ma_long ? t.taiex / t.ma_long - 1 : null;
    const target = d.core?.target ?? t.etf_target;
    const on = target === "00631L";
    const where = dist == null ? "" : `加權在 200 日線${dist >= 0 ? "上" : "下"} ${Math.abs(dist * 100).toFixed(1)}%，`;
    out.push({ key: "tw", label: "台股 ETF", word: on ? "拿 00631L" : target === "0050" ? "拿 0050" : "先不買",
      state: dist != null && Math.abs(dist) < 0.02 ? "warn" : on ? "on" : "off", dist, band: 0.02,
      summary: target ? `${where}核心 ETF 拿 ${target}。${on ? "跌破 200 日線下 2% 換成 0050。" : "站回 200 日線上 2% 換成 00631L。"}` : d.summary,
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
.line1 { display: flex; align-items: center; gap: 8px; min-width: 0; color: var(--text); }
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
.batch { margin-top: 4px; font-size: 0.85rem; }
.sellform { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 10px; margin-top: 10px; align-items: end; }
.sellform label { display: grid; gap: 4px; font-size: 0.82rem; color: var(--muted); }
.sellform .full { grid-column: 1 / -1; font-size: 0.8rem; }
.riskbox { border-top: 1px solid var(--line); padding-top: 10px; display: grid; gap: 4px; }
.caution { margin-top: 6px; font-size: 0.88rem; line-height: 1.5; color: var(--warn, #b45309); }
.shared { margin: -2px 4px 8px; font-size: 0.92rem; line-height: 1.45; }
.item .foot { margin-top: 4px; }
.acts { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
.acts button { min-height: 40px; }
.acts .muted { font-size: 0.8rem; }
.note { margin: -4px 4px 12px; line-height: 1.5; font-size: 0.82rem; }
.mrow { display: flex; align-items: center; gap: 10px; width: 100%; border: 0; background: none; padding: 0; text-align: left; min-height: 24px; }
.mname { color: var(--muted); font-size: 0.9rem; white-space: nowrap; }
.mword { flex: 1; white-space: nowrap; }
.dist { width: 52px; text-align: right; font-size: 0.85rem; color: var(--muted); }
.chev { color: var(--muted); font-size: 0.8rem; }
.explain { margin: 10px 0 0 20px; line-height: 1.55; font-size: 0.92rem; }
.explain .muted { margin-top: 4px; font-size: 0.82rem; }
.size { margin-top: 6px; font-weight: 600; }
.money { display: grid; gap: 10px; }
.capital { display: flex; align-items: center; gap: 8px; font-size: 0.9rem; }
.capital > span:first-child { width: 5em; flex: none; }
.capital input { flex: 1; min-width: 0; max-width: 220px; }
.check { display: flex; align-items: center; gap: 8px; font-size: 0.9rem; }
.check input { width: auto; }
.plan { margin: 0; line-height: 1.5; font-size: 0.85rem; }
.help summary, .notes summary { cursor: pointer; font-weight: 600; }
.help ul { margin: 10px 0 0; padding-left: 1.2em; line-height: 1.6; font-size: 0.92rem; }
.help dl { margin: 10px 0 0; font-size: 0.92rem; line-height: 1.5; }
.help dt { font-weight: 600; margin-top: 8px; }
.help dd { margin: 2px 0 0; color: var(--muted); }
.notes ul { margin: 8px 0 0; padding-left: 1.2em; font-size: 0.82rem; }
</style>
