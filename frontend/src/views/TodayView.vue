<template>
  <MeTabs />
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">讀不到資料：{{ error }} <NButton size="small" @click="load(true)">再試一次</NButton></div>
  <template v-else>
    <!-- 一句話：今天有沒有要你看的事（site.js todayTodo；市場首頁的今天卡、「我的」紅點同一套） -->
    <header class="verdict">
      <h1>{{ todo.headline }}</h1>
      <p class="sub">{{ todo.subline }}</p>
      <p class="muted dates">
        台股 {{ data.ready ? shortDate(data.date) : "—" }} 收盤
        <template v-if="data.us">・美股 {{ shortDate(data.us.date) }} 收盤</template>
      </p>
    </header>
    <!-- 資料過期：一行短的（驗收 4），點開看完整說明 -->
    <details v-if="banners.length" class="stalebox">
      <summary class="stale-line">{{ banners.map((b) => b.split("：")[0]).join("；") }}</summary>
      <p v-for="b in banners" :key="b" class="muted">{{ b }}</p>
    </details>
    <!-- 手機通知還沒開：放在上面問一次（12/23 審查：放在頁面最下面很難找到）；按「不用」就收起來，最下面還有開關 -->
    <PushCard placement="top" />
    <!-- 台股持倉沒登記完（只看台股 ETF＋個股）：先登記 -->
    <div v-if="register" class="card todo1">
      <h2 class="inline">{{ registerKind === "partial" ? "台股登記完了嗎？" : "先登記你券商裡現在有的股票" }}</h2>
      <p class="plan">{{ registerText(registerKind) }}</p>
      <div class="acts">
        <NButton type="primary" @click="router.push('/holdings')">照券商庫存登記</NButton>
        <NButton @click="markRegistered">台股都登記完了</NButton>
      </div>
    </div>
    <div v-if="otherTodos.length" class="card list todo1">
      <RouterLink v-for="x in otherTodos" :key="x.key" :to="x.to" class="item todo">{{ x.text }} →</RouterLink>
    </div>
    <!-- 你的持倉一眼看完（使用者 12/22：今天頁像雜訊；先給自己的錢） -->
    <RouterLink v-if="holdTotal" to="/holdings" class="card mine">
      <span class="muted">你的台股持倉・{{ holdTotal.n }} 檔</span>
      <span class="money-big"><span class="cur">NT$</span>{{ money(holdTotal.value) }}</span>
      <span><span class="pill" :class="sign(holdTotal.ret)">{{ holdTotal.pnl >= 0 ? "+" : "−" }}{{ money(Math.abs(holdTotal.pnl)) }} · {{ pct(holdTotal.ret) }}</span>
        <span v-if="holdTotal.missing.length" class="muted small">{{ holdTotal.missing.join("、") }} 缺價</span></span>
    </RouterLink>
    <!-- 兩條規則現在怎麼說：一張小卡、一行一條（使用者 12/22：不要問有沒有照做） -->
    <div class="card rules">
      <strong>規則現在怎麼說</strong>
      <p class="plan"><span class="tag">台股 ETF</span>{{ rule.line }}<span class="muted">（{{ shortDate(data.date) }}）</span></p>
      <p v-if="data.us" class="plan"><span class="tag">美股 QQQ</span>{{ usRule.line }}<span class="muted">（{{ shortDate(data.us.date) }}）</span></p>
    </div>
    <!-- 先看規則現在的狀態，再看這筆錢照規則會買成什麼（12/22 討論） -->
    <InvestBox :target="data.core?.target ?? data.detail?.etf_target ?? null" :stale="!!(twStale || data.notice)" />
    <div v-if="ruleMismatch" class="banner">網站每天用的規則和回測算的不是同一條（回測要重跑），下面的風險數字先別當真。</div>
    <details v-if="notes.length" class="card notes">
      <summary class="muted">這次更新有 {{ notes.length }} 項資料沒抓到</summary>
      <ul class="muted"><li v-for="n in notes" :key="n">{{ n }}</li></ul>
    </details>

    <!-- 之前選了已拿掉的配法：說明一次，不自動改 -->
    <div v-if="planNow.legacyNote" class="card">
      <h2 class="inline">你之前選的配法已經拿掉</h2>
      <p class="plan">{{ planNow.legacyNote }}</p>
      <div class="acts"><NButton @click="seenLegacyPlan">知道了</NButton></div>
    </div>

    <!-- 下半部收起來（使用者 12/22：今天頁下半部不知道要幹嘛）：要看再點開 -->
    <details class="card more">
      <summary>更多：本金和風險、個股候選、市場狀態、名詞解析</summary>
    <!-- 你登記的持股：規則現在的狀態（只是資訊；第二批起個股、美股、QQQ／QLD／TQQQ 都不出賣出卡） -->
    <template v-if="holdingRules.length">
      <h2>你登記的持股 <span class="count">規則現在的狀態</span></h2>
      <div class="card list">
        <div v-for="r in holdingRules" :key="r.key" class="item">
          <div class="line1">
            <strong>{{ r.stock_id }}</strong><span class="name">{{ r.name }}</span>
            <span class="chip mk">{{ r.market === "us" ? "美股" : "台股" }}</span>
          </div>
          <div v-for="l in r.lines" :key="l" class="reason">{{ l }}</div>
          <div class="muted foot">
            <span>收盤 {{ price(r.close) }}<template v-if="r.pnl != null">・<span :class="sign(r.pnl)">{{ pct(r.pnl) }}</span></template></span>
            <span>{{ r.note }}</span>
          </div>
        </div>
      </div>
    </template>

    <!-- 照規則每天算的個股候選：只是規則的結果，不是買進建議（不給股數、沒有買進按鈕） -->
    <template v-if="liveSignals.length">
      <h2>照規則每天算的個股候選 <span class="count">不是買進建議</span></h2>
      <p v-if="patternLine" class="muted note">{{ patternLine }}</p>
      <div class="card list">
        <div v-for="p in liveSignals" :key="`live-${p.stock_id}`" class="item">
          <RouterLink :to="`/details?stock=${p.stock_id}`" class="line1">
            <span class="chip">規則</span>
            <strong>{{ p.stock_id }}</strong><span class="name">{{ p.name }}</span>
          </RouterLink>
          <div class="reason">{{ p.reason }}</div>
          <div v-if="p.attention" class="attn small" :class="{ unknown: p.attention_status === 'unknown' }">{{ p.attention }}</div>
        </div>
      </div>
    </template>
    <p v-if="unknownPicks.length" class="muted note">另外 {{ unknownPicks.length }} 檔個股候選讀不到型態的狀態，先不列。</p>

    <p v-if="paperSignals.length" class="muted note">模擬帳戶今天另外照跑了 {{ paperSignals.length }} 檔模擬實驗的訊號，在<RouterLink to="/paper">模擬帳戶</RouterLink>看。</p>

    <!-- 我的錢 -->
    <h2>我的錢</h2>
    <div class="card money">
      <label class="capital">
        <span>台股本金</span>
        <NInputNumber :value="capital === '' ? null : Number(capital)" :show-button="false" :min="0" clearable
          :placeholder="costSum ? `空白＝持倉成本 ${money(costSum)}` : '打算放台股的全部錢'"
          :format="fmtMoney" :parse="parseMoney" :input-props="{ inputmode: 'numeric', 'aria-label': '台股本金' }"
          @update:value="(v) => (capital = v == null ? '' : v)"><template #prefix>NT$</template></NInputNumber>
      </label>
      <div class="plans">
        <strong class="legend">網站算數字用的配法</strong>
        <p class="plan">{{ planNow.current }}</p>
        <div v-for="x in planNow.parts" :key="x.text" class="planopt">
          <span class="chip">{{ x.bucket }}</span>
          <span>{{ Math.round(x.share * 100) }}%：{{ x.text }}</span>
        </div>
        <p class="muted stat">{{ planNow.later }}</p>
        <p v-if="planStat" class="muted stat">{{ planStat }}</p>
        <p v-if="plan === 'stocks' && stocksNote" class="muted stat">{{ stocksNote }}</p>
      </div>
      <div class="realmoney">
        <strong>你的真錢</strong> <span class="chip">你說的</span>
        <p class="plan">{{ realMoneyLine(data.decisions) }}</p>
      </div>
      <p class="muted plan">{{ planText }}本金存在網站上，換手機也一樣。</p>
      <label class="capital">
        <span>手續費折扣</span>
        <NInputNumber :value="feeDiscount === '' ? null : Math.round(Number(feeDiscount) * 100) / 10" :show-button="false" :min="1" :max="10"
          :input-props="{ inputmode: 'decimal', 'aria-label': '手續費折扣' }"
          @update:value="(v) => v != null && (feeDiscount = v)"><template #suffix>折</template></NInputNumber>
        <span class="muted">券商給的手續費折扣，例如 6 折、2.8 折（算賺賠和買賣費用用）</span>
      </label>
      <p v-if="settings.error" class="muted plan">本金暫時存不到網站上（{{ settings.error }}），先存在這台裝置。</p>
      <div v-if="exposure" class="riskbox">
        <strong>風險總覽（台股，照你登記的持股算）</strong>
        <p class="plan">手上市值約 NT${{ money(exposure.value) }}，等於押了 NT${{ money(exposure.beta) }} 的大盤（槓桿 ETF 像 00631L 算兩倍）<template v-if="exposure.ratio">，是本金的 {{ (exposure.ratio * 100).toFixed(0) }}%</template>。</p>
        <p class="plan">加權指數如果再跌 10%，帳面大約少 NT${{ money(exposure.beta * 0.1) }}；如果像 2022 年那樣從高點跌掉大約三成，大約少 NT${{ money(exposure.beta * 0.32) }}。00631L 是每天兩倍，連續大跌時會少得比這更多。</p>
        <p class="plan">還沒賣的 <span :class="sign(exposure.unreal)">{{ exposure.unreal >= 0 ? "賺" : "賠" }} NT${{ money(Math.abs(exposure.unreal)) }}</span>；已經賣掉的合計 <span :class="sign(exposure.realized)">{{ exposure.realized >= 0 ? "賺" : "賠" }} NT${{ money(Math.abs(exposure.realized)) }}</span>（已扣費用）。</p>
      </div>
      <!-- 回測配法的跌幅：是網站假設的配法，不是你手上的持股（獨立審查 b/e-1：以前和上面那段放在一起，看起來互相矛盾） -->
      <details class="caution plan">
        <summary>網站假設的配法，回測最慘跌多少（不是你手上的持股）</summary>
        {{ risk }}
      </details>
    </div>

    <!-- 你不在的時候兩位代定的事（T-decisions-v3 定稿文字，config/site_notice.json） -->
    <details class="card decide">
      <summary><strong>{{ decide.header }}</strong></summary>
      <dl>
        <template v-for="x in decide.items.filter((i) => TODAY_KEYS.includes(i.key))" :key="x.key">
          <dt>{{ x.title }} <span class="chip">{{ x.label }}</span></dt>
          <dd>{{ x.text }}</dd>
        </template>
      </dl>
      <p class="muted plan">其他代定的研究設定在「策略回測」頁最下面。</p>
    </details>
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
    <p v-if="whipsaw" class="card muted">{{ whipsaw }}</p>
    <p class="muted note">藍色＝規則積極（台股規則拿 00631L／QQQ 規則持有），灰色＝規則保守（拿 0050／QQQ 放現金），琥珀色＝在界線附近，規則還沒換。條上中間那條線是 200 日線。</p>

    <PushCard placement="bottom" />

    <!-- 說明 -->
    <details class="card help">
      <summary>名詞解析</summary>
      <dl>
        <dt>加權指數</dt><dd>台灣上市股票整體的指數，可以想成「台股大盤」。</dd>
        <dt>ETF 換檔規則</dt><dd>跟著 200 日線換檔的規則：加權在 200 日線上 2% 以上是積極狀態（規則拿 00631L），下 2% 以下是保守狀態（規則拿 0050），中間不換。網站只顯示規則的狀態，不對你真錢的 0050／00631L 出買賣卡。</dd>
        <dt>QQQ 200 日線</dt><dd>QQQ 收盤在 200 日線上 1% 以上是持有狀態，下 1% 以下是放現金狀態，中間不換。你有沒有照這條在做，還待你確認。</dd>
        <dt>一直拿 0050</dt><dd>不管規則怎麼換都拿著的 0050，讓起伏小一點。</dd>
        <dt>配法</dt><dd>網站算回測和風險數字時，假設兩份各佔多少。現在照一半一半算；這不是給你真錢的比例建議，比例 1 月由你選。</dd>
        <dt>長期、量化</dt><dd>長期＝一直拿著、不看訊號的那份；量化＝照規則買賣的那份。兩份分開看。</dd>
        <dt>回測</dt><dd>拿過去的股價，照同樣的規則從頭算一遍會怎樣。只能看出規則以前表現如何，不保證以後一樣。</dd>
        <dt>模擬實驗</dt><dd>還在測試的策略：只在模擬帳戶裡跑，期滿前瞻檢查過了才會開始談要不要用真錢。</dd>
        <dt>200 日線</dt><dd>過去 200 個交易日（大約一年）收盤價的平均。指數在它上面，通常代表長期往上。</dd>
        <dt>緩衝帶</dt><dd>離 200 日線台股 2%、美股 1% 以內，規則先不換，避免來回換。</dd>
        <dt>20 日線</dt><dd>過去 20 個交易日（大約一個月）的平均價。個股的出場規則看收盤有沒有跌破它（有些型態用 50 日線，狀態那一行會寫是哪一條）。</dd>
        <dt>停損價</dt><dd>你自己設的價位：規則上收盤跌到這裡就出場。網站只寫有沒有碰到，不叫你賣；隔天跳空大跌時，實際會虧得更多。</dd>
        <dt>0050</dt><dd>元大台灣50，一次買進台灣市值最大的 50 家公司。</dd>
        <dt>00631L</dt><dd>元大台灣50正2，每天漲跌約是 0050 的兩倍（兩倍槓桿）。賺得快也虧得快，一天可能跌近兩成；連續上下震盪時還會慢慢虧損。</dd>
        <dt>QQQ</dt><dd>追蹤美國那斯達克 100 指數的 ETF，主要是大型科技股。</dd>
        <dt>張、零股</dt><dd>1 張＝1,000 股；不到 1,000 股叫零股。</dd>
        <dt>除息</dt><dd>公司發現金股利那天，股價會少掉股利那麼多，不是真的跌。網站看停損價時會跟著調。</dd>
      </dl>
    </details>
    </details>
  </template>
</template>

<script setup>
import { NButton, NInputNumber, useDialog } from "naive-ui";
import { ask } from "../ask.js";
import { fmtMoney, parseMoney } from "../holdings.js";
const dialog = useDialog();
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import DistanceBar from "../components/DistanceBar.vue";
import { api, getToday, money, pct, price, sign } from "../api.js";
import { loadSettings, normDiscount, settings } from "../settings.js";
import { marketExposure, totals } from "../holdings.js";
import InvestBox from "../components/InvestBox.vue";
import PushCard from "../components/PushCard.vue";
import { splitStockPicks, stocksPlanNote } from "../picks.js";
import {
  LEGACY_SEEN, PLAN_W, TODAY_KEYS, decisionsView, etfRuleCard, holdingRuleCards, planInfo, planKey, realMoneyLine,
  registerDoneConfirm, registerState, registerText, todayTodo, twRuleWord, usRuleCard, twUpdateLine, worstText } from "../site.js";
import { getForward } from "../todo.js";
import PLAN_STATS from "../plans.json";

// 協調者裁定（12/21；第二批擴大）：網站不對你的真錢做任何買賣或比例建議。
// 0050／00631L、QQQ／QLD／TQQQ、你登記的個股都不出買賣卡，只寫「規則現在的狀態」；照規則算出的個股候選也只列出來，
// 不給股數、沒有買進按鈕。判斷都在 site.js（有 node 測試），這裡只呼叫。

const router = useRouter();
const data = ref(null);
const holdings = ref([]);
const loading = ref(true);
const error = ref("");
const open = ref("");
const trades = ref([]);
const tradesFailed = ref("");
const forwardNeeds = ref(0);

// 本金存在網站上（settings.js），換裝置也一樣；只用來算風險那幾句
const capital = computed({ get: () => settings.capital ?? "", set: (v) => { settings.capital = v === "" || v == null ? null : Number(v); } });
const feeDiscount = computed({ get: () => settings.fee_discount ?? "", set: (v) => { const x = normDiscount(v); if (x) settings.fee_discount = x; } });
// 配法唯讀：網站上不能再選（比例 1 月由使用者選，問卷第 5 題）
const plan = computed(() => planKey(settings.plan));
const planNow = computed(() => planInfo(settings.plan, data.value?.plan_names || {}, settings.plan_note));
const W = computed(() => PLAN_W[plan.value]);
const months = (days) => Math.round(days / 30.4);
const planText = computed(() => {
  const w = W.value;
  if (plan.value === "stocks") return "網站算數字時：七成照 ETF 換檔規則；個股每檔約 6%，最多 5 檔。";
  if (!w.base) return "網站算數字時：全部照 ETF 換檔規則。";
  return `網站算數字時：${Math.round(w.rule * 10)} 成照 ETF 換檔規則、${Math.round(w.base * 10)} 成一直拿 0050（模擬裡每年 1 月調回）。`;
});
// 現況配法的回測數字（plans.json）：標明是修正前的算法
const backtestSource = computed(() => data.value?.sources?.backtest?.text || "回測數字是用修正前的算法算的，1 月重新驗證後更新。");
const planStat = computed(() => {
  const p = PLAN_STATS.plans[plan.value];
  if (!p) return "";
  return `回測每年平均 ${pct(p.all.cagr, 0)}；最慘從高點跌 ${(Math.abs(p.all.max_drawdown) * 100).toFixed(0)}%，${worstText(p)}，最久 ${months(p.longest_underwater_days)} 個月沒回到高點（資料到 ${p.data_through}）。${backtestSource.value}`;
});
const ruleMismatch = computed(() => !!(data.value?.core?.rule_id && PLAN_STATS.rule_id && data.value.core.rule_id !== PLAN_STATS.rule_id));
// 沒填本金就用持倉的成本合計（每天投錢，手填的本金很快就對不上；獨立審查 a/d-11）
const costSum = computed(() => totals(twHold.value).tw?.costAmt || 0);
const cap = computed(() => Number(capital.value) || costSum.value || 0);

async function load(fresh = false) {
  loading.value = true;
  error.value = "";
  const [t, h, tr] = await Promise.allSettled([getToday(fresh), api.get("/holdings"), api.get("/trades"), loadSettings(fresh)]);
  trades.value = tr.status === "fulfilled" ? tr.value : [];
  // 讀不到賣出紀錄：已經賣掉的合計先不算
  tradesFailed.value = tr.status !== "fulfilled" ? tr.reason.message : "";
  if (t.status === "fulfilled") data.value = t.value; else error.value = t.reason.message;
  // 讀不到持倉時不能當成空手（會被當成「還沒登記」）
  if (h.status === "fulfilled") holdings.value = h.value;
  else if (!error.value) error.value = `讀不到你的持倉（${h.reason.message}）`;
  loadedAt = Date.now();
  loading.value = false;
  // 前瞻檢查碰到條件、等你決定的件數（讀不到就當 0，不影響這頁）
  getForward(fresh).then((f) => (forwardNeeds.value = f?.needs_user || 0)).catch(() => {});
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

const timeOf = (iso) => new Date(iso).toLocaleString("zh-TW", { timeZone: "Asia/Taipei", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
const banners = computed(() => {
  const d = data.value;
  const out = [];
  if (d?.notice?.text) {
    // 暫停公告由最上面那條（App.vue）顯示，每頁同一個位置
  } else if (d?.ready && (d.stale || twFailed.value)) {
    out.push(twUpdateLine({ date: d.date, expected: d.expected, failedAt: twFailed.value || "", failedText: twFailed.value ? timeOf(twFailed.value) : "" })
      + (cal.value.tw_known === false ? "（網站還不知道今年的國定假日，如果剛好放假就不用管這段。）" : ""));
  }
  if (tradesFailed.value) out.push(`讀不到你的賣出紀錄（${tradesFailed.value}），已經賣掉的合計先不算，過幾分鐘重新整理。`);
  const u = d?.us;
  if (u && (u.stale || usFailed.value) && !d?.notice) {
    out.push(`美股${usFailed.value ? `的更新沒跑完（${timeOf(usFailed.value)}）` : "的更新好像停了"}：現在看到的是 ${shortDate(u.date)} 收盤的資料，最新應該是 ${shortDate(u.expected)}。`);
  }
  return out;
});
// 最近 30 個交易日來回換了 2 次以上：在界線附近打轉（只是說明規則的狀態）
const whipsaw = computed(() => {
  const sw = data.value?.core?.switches_30d || [];
  return sw.length >= 2 ? `最近 30 個交易日規則換了 ${sw.length} 次（${sw.map((x) => `${shortDate(x.date)} 換 ${x.to}`).join("、")}）。加權在界線附近來回時就會這樣，回測也算進去了。` : "";
});
const notes = computed(() => [...(data.value?.health?.notes || []), ...(data.value?.us?.health?.notes || [])]);

// ---------- 持倉 ----------
const twHold = computed(() => holdings.value.filter((h) => h.market !== "us"));
const sum = (xs) => xs.reduce((a, b) => a + b, 0);

// ---------- 規則的狀態（只是資訊） ----------
const T = computed(() => data.value?.core?.target ?? data.value?.detail?.etf_target ?? null);
const rule = computed(() => etfRuleCard(data.value?.etf_rule, T.value, data.value?.ready ? data.value.date : null));
const usRule = computed(() => {
  const u = data.value?.us;
  return usRuleCard(u?.rule, u ? u.on : null, u?.detail?.dist ?? null, u?.detail?.band ?? 0.01, !!u?.detail?.changed);
});
// 你登記的持股（個股、美股、QQQ／QLD／TQQQ）：規則現在的狀態；舊後端只有 alerts 時也轉成狀態，不出賣出卡
const holdingRules = computed(() => holdingRuleCards(data.value?.holding_rules, data.value?.alerts));
// 代定事項（頁首、各項、真錢那句）：API 讀不到就用 site.js 內建的
const decide = computed(() => decisionsView(data.value?.decisions));
// 台股持倉沒登記完（只看台股 ETF＋個股；按「台股都登記完了」之前都算沒登記完）
const registerKind = computed(() => registerState({ holdings: holdings.value, done: settings.holdings_done === true }));
const register = computed(() => registerKind.value !== null);
// 登記持股那件事已經有自己的卡（有按鈕），清單裡就不再列一次
const otherTodos = computed(() => todo.value.items.filter((x) => !(register.value && x.key === "register")));
function markRegistered() {
  ask(dialog, registerDoneConfirm(twHold.value.length), { yes: "都登記完了" }).then((ok) => { if (ok) settings.holdings_done = true; });
}
// 今天要做的事（標題、清單）：和市場首頁的今天卡、「我的」紅點同一套
const todo = computed(() => todayTodo({
  ready: !!(data.value?.ready || data.value?.us), registerKind: registerKind.value, legacyNote: planNow.value.legacyNote,
  forwardNeeds: forwardNeeds.value, paused: !!data.value?.notice, stale: twStale.value,
}));

// ---------- 個股候選（只列出來，不是買進建議） ----------
// 狀態從 API 的 patterns 來（後端照 status.py 算）：live＝照規則每天算的、paper＝模擬實驗
const stockSplit = computed(() => splitStockPicks(data.value?.picks, data.value?.patterns));
const stocksNote = computed(() => stocksPlanNote(data.value?.patterns));
const liveSignals = computed(() => stockSplit.value.live);
const paperSignals = computed(() => stockSplit.value.paper);
const unknownPicks = computed(() => stockSplit.value.unknown);
const patternLine = computed(() => {
  const live = (data.value?.patterns || []).filter((p) => p.status === "live").map((p) => p.name);
  return live.length ? `照規則每天算的型態：${live.join("、")}。網站不算股數，也不叫你買。` : "";
});

// ---------- 風險總覽：手上的台股等於押了多少加權指數（00631L 算兩倍）；只是資訊 ----------
// holdings.js：押了多少大盤和部位分析同一個算法；還沒賣的賺賠扣掉賣出費用，跟券商 App 一樣
const holdTotal = computed(() => {
  const t = totals(twHold.value, settings.fee_discount).tw;
  return t && t.priced ? t : null;
});
const exposure = computed(() => {
  const rows = twHold.value.filter((h) => h.close != null);
  if (!rows.length) return null;
  const { value, exposure: beta } = marketExposure(rows);
  const unreal = totals(rows, settings.fee_discount).tw?.pnl ?? 0;
  const realized = sum(trades.value.filter((t) => t.market !== "us" && t.pnl != null).map((t) => t.pnl));
  return { value, beta, unreal, realized, ratio: cap.value > 0 ? beta / cap.value : null };
});
const dateText = (s) => (s.length === 7 ? `${s.slice(0, 4)} 年 ${Number(s.slice(5, 7))} 月` : `${s.slice(0, 4)}/${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`);
const risk = computed(() => {
  const p = PLAN_STATS.plans[plan.value];
  if (!p) return "";
  const dd = Math.abs(p.all.max_drawdown);
  let recent = "";
  if (p.recent_drop != null && p.recent_drop_dates) {
    const [a, b] = p.recent_drop_dates;
    const same = Math.abs(Math.abs(p.recent_drop) - dd) < 0.005;
    recent = `最近一次大跌是 ${dateText(a)} 到 ${dateText(b)}，跌了 ${(Math.abs(p.recent_drop) * 100).toFixed(0)}%${same ? "，就是回測裡最慘的一次" : ""}。`;
  }
  const base = `先想清楚：照回測，這個配法最慘曾經從高點跌掉 ${(dd * 100).toFixed(0)}%，${worstText(p)}，最久大約 ${months(p.longest_underwater_days)} 個月才回到之前的高點。${recent}`;
  const m = cap.value > 0 ? `以台股本金 NT$${money(cap.value)} 來說，帳面一度少掉 NT$${money(cap.value * dd)} 是可能的。` : "只放跌掉也不會影響生活的錢。";
  return `${base}${m}（回測＝拿過去的股價照規則算一遍，不保證以後一樣。${backtestSource.value}）`;
});

function seenLegacyPlan() { settings.plan_note = LEGACY_SEEN; }

const markets = computed(() => {
  const d = data.value;
  const out = [];
  if (d.ready) {
    const t = d.detail || {};
    const dist = t.taiex && t.ma_long ? t.taiex / t.ma_long - 1 : null;
    const target = d.core?.target ?? t.etf_target;
    const on = target === "00631L";
    const where = dist == null ? "" : `加權在 200 日線${dist >= 0 ? "上" : "下"} ${Math.abs(dist * 100).toFixed(1)}%，`;
    const ruleText = `規則：加權在 200 日線上 2% 以上是積極狀態（規則拿 00631L）、下 2% 以下是保守狀態（規則拿 0050），中間不換${d.core?.rule_id ? `（規則版本 ${d.core.rule_id}）` : ""}。`;
    out.push({ key: "tw", label: "ETF 換檔規則", word: twRuleWord(target),
      state: dist != null && Math.abs(dist) < 0.02 ? "warn" : on ? "on" : "off", dist, band: 0.02,
      summary: target ? `${where}${etfRuleCard(null, target).line}${ruleText}${etfRuleCard(null, target).note}` : d.summary,
      numbers: t.taiex ? `加權 ${money(t.taiex)}・200 日線 ${money(t.ma_long)}・上下 2% 的界線 ${money(t.ma_long * 1.02)}／${money(t.ma_long * 0.98)}・資料 ${d.date}` : "" });
  } else {
    out.push({ key: "tw", label: "台股 ETF", word: "沒有資料", state: "off", dist: null, summary: d.message });
  }
  if (d.us) {
    const u = d.us.detail || {};
    const band = u.band ?? 0.01;
    out.push({ key: "us", label: "QQQ 200 日線", word: d.us.on ? "持有（規則）" : "放現金（規則）",
      state: u.dist != null && Math.abs(u.dist) < band ? "warn" : d.us.on ? "on" : "off", dist: u.dist ?? null, band,
      summary: `${usRule.value.line}${usRule.value.note}`,
      numbers: `QQQ ${price(u.qqq)}・200 日線 ${price(u.ma200)}${u.since ? `・${u.since} 起${d.us.on ? "轉強" : "轉弱"}` : ""}・資料 ${d.us.date}（台灣時間隔天清晨更新）` });
  } else {
    out.push({ key: "us", label: "QQQ 200 日線", word: "還沒更新", state: "off", dist: null,
      summary: "美股收盤後的更新還沒跑過（台灣時間清晨）。" });
  }
  return out;
});
</script>

<style scoped>
.stalebox > summary { list-style: none; cursor: pointer; }
.stalebox > summary::-webkit-details-marker { display: none; }
.stalebox p { margin: 0 4px 8px; }
.rules { display: grid; gap: 6px; }
.rules p { margin: 0; }
.rules .tag { display: inline-block; min-width: 5.5em; color: var(--muted); font-size: var(--fs-small); }
.rules .small { font-size: var(--fs-small); }
.more > summary { cursor: pointer; font-weight: 600; }
/* 「更多」裡面不再一層一層畫框（設計審查 r12-3）：第二層改淡底、不畫邊 */
.more .card { background: var(--card-2); border: 0; box-shadow: none; border-radius: var(--r-inner); }
.more[open] > summary { margin-bottom: 8px; }
.mine { display: grid; gap: 6px; color: var(--text); }
.mine .small { margin-left: 8px; }
/* 唯一要你動手的事：左邊一條藍色（設計審查 4） */
.todo1 { border-left: 3px solid var(--accent); }
.verdict { padding: 8px 4px 4px; }
.verdict h1 { font-size: var(--fs-h1); line-height: 1.3; margin: 0; }
.verdict .sub { margin: 4px 0 0; font-size: var(--fs-body); color: var(--muted); }
.dates { margin: 6px 0 4px; }
.row-card { display: block; color: var(--text); }
.line1 { display: flex; align-items: center; gap: 8px; min-width: 0; color: var(--text); }
.line1 strong { font-size: var(--fs-title); }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 1; }
.chip.mk { margin-left: auto; }
.line2 { margin: 8px 0 2px; font-size: var(--fs-title); font-weight: 600; }
.swap { font-size: var(--fs-body); margin-top: 2px; color: var(--on); }
.foot { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-top: 6px; font-size: var(--fs-small); }
.list { padding: 0 16px; }
.item { display: block; color: var(--text); padding: 14px 0; border-bottom: 1px solid var(--line); }
.item:last-child { border-bottom: 0; }
.reason { margin: 6px 0 0; line-height: 1.45; font-size: var(--fs-body); }
.batch { margin-top: 4px; font-size: var(--fs-small); }
.sellform { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 10px; margin-top: 10px; align-items: end; }
.sellform label { display: grid; gap: 4px; font-size: var(--fs-small); color: var(--muted); }
.sellform .full { grid-column: 1 / -1; font-size: var(--fs-small); }
.riskbox { border-top: 1px solid var(--line); padding-top: 10px; display: grid; gap: 4px; }
.caution { margin-top: 6px; font-size: var(--fs-small); line-height: 1.5; color: var(--warn, #b45309); }
.shared { margin: -2px 4px 8px; font-size: var(--fs-body); line-height: 1.45; }
.item .foot { margin-top: 4px; }
.acts { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
.acts button { min-height: 40px; }
.acts .muted { font-size: var(--fs-small); }
.note { margin: -4px 4px 12px; line-height: 1.5; font-size: var(--fs-small); }
.mrow { display: flex; align-items: center; gap: 10px; width: 100%; border: 0; background: none; padding: 0; text-align: left; min-height: 24px; }
.mname { color: var(--muted); font-size: var(--fs-body); white-space: nowrap; flex: none; }
.mword { flex: 1; min-width: 0; white-space: normal; }
@media (max-width: 480px) { .mrow :deep(svg.bar) { display: none; } }
.dist { width: 52px; text-align: right; font-size: var(--fs-small); color: var(--muted); }
.chev { color: var(--muted); font-size: var(--fs-small); }
.explain { margin: 10px 0 0 20px; line-height: 1.55; font-size: var(--fs-body); }
.explain .muted { margin-top: 4px; font-size: var(--fs-small); }
.size { margin-top: 6px; font-weight: 600; }
.steps { margin: 8px 0 0; padding-left: 1.3em; line-height: 1.55; font-size: var(--fs-small); }
.steps li + li { margin-top: 4px; }
.money { display: grid; gap: 10px; }
.capital { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; font-size: var(--fs-body); }
.capital > .muted { flex-basis: 100%; font-size: var(--fs-small); }
.capital > span:first-child { width: 5em; flex: none; }
.capital input { flex: 1; min-width: 0; max-width: 220px; }
.check { display: flex; align-items: center; gap: 8px; font-size: var(--fs-body); }
.check input { width: auto; }
.plan { margin: 0; line-height: 1.5; font-size: var(--fs-small); }
.plans { border: 0; padding: 0; margin: 0; display: grid; gap: 8px; }
.plans legend { font-size: var(--fs-body); margin-bottom: 4px; }
.planopt { display: flex; gap: 8px; align-items: flex-start; font-size: var(--fs-body); line-height: 1.4; }
.planopt input { width: auto; margin-top: 3px; }
.stat { display: block; font-size: var(--fs-small); line-height: 1.45; }
.plans .legend { font-size: var(--fs-body); }
.realmoney { border-top: 1px solid var(--line); padding-top: 10px; display: grid; gap: 4px; }
.realmoney .chip { justify-self: start; }
h2.inline { margin: 0 0 6px; }
.help summary, .notes summary { cursor: pointer; font-weight: 600; }
.help ul { margin: 10px 0 0; padding-left: 1.2em; line-height: 1.6; font-size: var(--fs-body); }
.help dl { margin: 10px 0 0; font-size: var(--fs-body); line-height: 1.5; }
.help dt { font-weight: 600; margin-top: 8px; }
.help dd { margin: 2px 0 0; color: var(--muted); }
.notes ul { margin: 8px 0 0; padding-left: 1.2em; font-size: var(--fs-small); }
.stale { margin: -6px 4px 10px; font-size: var(--fs-small); line-height: 1.45; }
.attn { margin: 4px 0 0; color: var(--warn, #d29922); }
.attn.unknown { color: var(--muted, #8b949e); }
</style>
