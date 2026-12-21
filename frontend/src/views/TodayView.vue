<template>
  <MeTabs />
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
    <!-- 你不在的時候兩位代定的事（T-decisions-v3 定稿文字，config/site_notice.json） -->
    <details class="card decide">
      <summary><strong>{{ decide.header }}</strong></summary>
      <dl>
        <template v-for="x in decide.items" :key="x.key">
          <dt>{{ x.title }} <span class="chip">{{ x.label }}</span></dt>
          <dd>{{ x.text }}</dd>
        </template>
      </dl>
    </details>
    <!-- 台股持倉沒登記完（只看台股 ETF＋個股）：先登記，不出買單 -->
    <div v-if="register" class="card">
      <h2 class="inline">{{ registerKind === "partial" ? "台股登記完了嗎？" : "先登記你券商裡現在有的股票" }}</h2>
      <p class="plan">{{ registerText(registerKind) }}</p>
      <div class="acts">
        <button class="primary" @click="router.push('/holdings')">照券商庫存登記</button>
        <button @click="markRegistered">台股都登記完了</button>
      </div>
    </div>
    <!-- ETF 換檔規則現在的狀態：只是資訊，網站不對你真錢的 0050／00631L 出買賣卡（協調者裁定） -->
    <div class="card">
      <h2 class="inline">{{ rule.title }}</h2>
      <p class="plan">{{ rule.line }}</p>
      <p class="muted plan">{{ rule.dateText }}</p>
      <p class="caution plan">{{ rule.note }}</p>
    </div>
    <div v-if="ruleMismatch" class="banner">網站每天用的規則和回測算的不是同一條（回測要重跑），下面的風險數字先別當真。</div>
    <div v-if="done" class="card">
      <p class="plan">{{ done.text }}</p>
      <template v-if="pnlAsk">
        <p class="plan">要把這筆{{ done.pnl >= 0 ? "賺" : "賠" }}的錢算進{{ pnlAsk.label }}嗎？算進去：本金從 {{ pnlAsk.unit }}{{ money(pnlAsk.from) }} 變成 {{ pnlAsk.unit }}{{ money(pnlAsk.to) }}，網站照你實際有的錢算。不要：本金不變。</p>
        <div class="acts">
          <button class="primary" @click="takePnl(true)">算進去</button>
          <button @click="takePnl(false)">不要</button>
        </div>
      </template>
    </div>
    <details v-if="notes.length" class="card notes">
      <summary class="muted">這次更新有 {{ notes.length }} 項資料沒抓到</summary>
      <ul class="muted"><li v-for="n in notes" :key="n">{{ n }}</li></ul>
    </details>

    <!-- 之前選了已拿掉的配法：說明一次，不自動改 -->
    <div v-if="planNow.legacyNote" class="card">
      <h2 class="inline">你之前選的配法已經拿掉</h2>
      <p class="plan">{{ planNow.legacyNote }}</p>
      <div class="acts"><button @click="seenLegacyPlan">知道了</button></div>
    </div>

    <!-- 要賣 -->
    <template v-if="sellCards.length">
      <h2>要賣 <span class="count">{{ sellCards.length }} 檔</span></h2>
      <div v-for="s in sellCards" :key="s.key" class="card row-card">
        <div class="line1">
          <span class="chip sell">賣出</span>
          <strong>{{ s.stock_id }}</strong><span class="name">{{ s.name }}</span>
          <span class="chip mk">{{ s.market === "us" ? "美股" : "台股" }}</span>
        </div>
        <div class="line2">賣 {{ s.market === "us" ? `${money(s.shares)} 股` : lotsText(s.shares) }}</div>
        <div class="muted">{{ s.why }}</div>
        <div v-if="s.progress" class="muted">{{ s.progress }}</div>
        <div v-if="s.then" class="swap">{{ s.then }}</div>
        <ol class="steps"><li v-for="x in s.steps" :key="x">{{ x }}</li></ol>
        <div class="muted foot">
          <span>收盤 {{ price(s.close) }}<template v-if="s.pnl != null">・<span :class="sign(s.pnl)">{{ pct(s.pnl) }}</span></template></span>
        </div>
        <div v-if="!sellForm[s.key]" class="acts">
          <button class="primary" @click="openSell(s)">我賣了</button>
          <span class="muted">券商顯示成交後再按，記下成交價和賺賠</span>
        </div>
        <form v-else class="sellform" @submit.prevent="markSold(s)">
          <label>賣了幾股（1 張＝1,000 股，8 張填 8000）<input v-model.number="sellForm[s.key].shares" type="number" inputmode="numeric" min="1" :placeholder="`照成交回報，這次要賣 ${money(s.shares)}`" required /></label>
          <label>成交價<input v-model.number="sellForm[s.key].price" type="number" inputmode="decimal" step="0.01" min="0" placeholder="照券商成交回報填" required /></label>
          <button class="primary" type="submit" :disabled="busy">記下來</button>
          <button type="button" @click="closeSell(s.key)">取消</button>
          <span class="muted full">整股和零股成交價不一樣的話，分兩次按「我賣了」各記一次。只賣一部分也可以，網站會提醒你賣剩下的。</span>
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
          <ol v-if="steps(b).length" class="steps"><li v-for="x in steps(b)" :key="x">{{ x }}</li></ol>
          <div v-if="b.stop" class="muted foot"><span>停損 {{ price(b.stop) }}（{{ pct(b.stop / b.close - 1) }}），收盤跌破就賣</span></div>
          <div v-if="b.shares > 0" class="acts">
            <button @click="markBought(b)">我買了</button>
            <span class="muted">券商顯示成交後再按：帶到持倉，改成實際成交的股數和價格</span>
          </div>
        </div>
      </div>
      <p v-if="extraPicks.length" class="muted note">
        另外 {{ extraPicks.length }} 檔也符合（{{ extraPicks.map((p) => p.stock_id).join("、") }}），但個股最多同時拿 5 檔，先不買。
      </p>
    </template>
    <p v-else-if="stocksOn && slotsLeft === 0 && pickedStocks.length" class="muted note">個股已經有 5 檔，滿了，今天列出的先不買。</p>
    <p v-if="!stocksOn && pickedStocks.length" class="muted note">
      今天有 {{ pickedStocks.length }} 檔個股候選，網站現在的配法不買個股。
    </p>
    <p v-if="patternLine && (stocksOn || pickedStocks.length)" class="muted note">{{ patternLine }}</p>
    <p v-if="unknownPicks.length" class="muted note">另外 {{ unknownPicks.length }} 檔個股候選讀不到型態的狀態，先不列成要買的。</p>

    <!-- 模擬實驗型態的訊號：只是模擬帳戶今天照跑的，不是買進建議（不給股數、沒有「我買了」） -->
    <template v-if="paperSignals.length">
      <h2>模擬帳戶今天照跑的訊號（不是買進建議）</h2>
      <p class="muted note">{{ paperNote }}</p>
      <div class="card list">
        <div v-for="p in paperSignals" :key="`paper-${p.stock_id}`" class="item">
          <RouterLink :to="`/details?stock=${p.stock_id}`" class="line1">
            <span class="chip">模擬</span>
            <strong>{{ p.stock_id }}</strong><span class="name">{{ p.name }}</span>
            <span class="chip mk">{{ p.pattern_name }}</span>
          </RouterLink>
          <div class="reason">{{ p.reason }}</div>
        </div>
      </div>
    </template>

    <p v-if="!register && !sellCards.length && !buys.length && data.ready" class="card muted">
      {{ holdings.length ? "沒有要賣的，也沒有要買的。" : "沒有要賣的。" }}0050／00631L 網站不出買賣卡，規則的狀態看上面。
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
      <p v-if="twLeft" class="muted plan">{{ twLeft }}</p>
      <p v-if="usLeft" class="muted plan">{{ usLeft }}</p>
      <p class="muted plan">{{ planText }}本金存在網站上，換手機也一樣。</p>
      <label class="capital">
        <span>手續費折扣</span>
        <input v-model.lazy="feeDiscount" type="number" inputmode="decimal" min="0.1" max="100" step="0.05" />
        <span class="muted">6 折填 0.6 或 6 都可以</span>
      </label>
      <p v-if="settings.error" class="muted plan">本金和配法暫時存不到網站上（{{ settings.error }}），先存在這台裝置。</p>
      <div v-if="exposure" class="riskbox">
        <strong>風險總覽（台股）</strong>
        <p class="plan">手上市值約 NT${{ money(exposure.value) }}，等於押了 NT${{ money(exposure.beta) }} 的大盤（00631L 算兩倍）<template v-if="exposure.ratio">，是本金的 {{ (exposure.ratio * 100).toFixed(0) }}%</template>。</p>
        <p class="plan">加權指數如果再跌 10%，帳面大約少 NT${{ money(exposure.beta * 0.1) }}；跌 30% 大約少 NT${{ money(exposure.beta * 0.3) }}（00631L 連續大跌時會少得更多）。</p>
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
    <p v-if="whipsaw" class="card muted">{{ whipsaw }}</p>
    <p class="muted note">藍色＝規則進場（台股規則拿 00631L／QQQ 規則持有），灰色＝規則出場（拿 0050／QQQ 放現金），琥珀色＝在界線附近，規則還沒換。條上中間那條線是 200 日線。這些都是規則的狀態，不是對你真錢的建議。</p>

    <!-- 說明 -->
    <details class="card help">
      <summary>第一次下單要準備什麼？</summary>
      <ul>
        <li>要先開<b>證券戶</b>（在券商開，例如用手機 App 開戶）和<b>交割戶</b>（綁定的銀行帳戶，買股票的錢從這裡扣）。開好通常要幾天。</li>
        <li>00631L 是槓桿型 ETF：要買之前，要先在券商簽<b>槓桿型 ETF 風險預告書</b>，券商可能還會確認你的交易經驗。</li>
        <li>在券商 App 下單時選：<b>現股</b>（不要選融資、融券）、<b>限價</b>、<b>ROD</b>（當天有效）。</li>
        <li>1,000 股以上用「整股」下單；不到 1,000 股的部分用「零股」另外下一張單。例如「買 2 張＋零股 692 股」就是兩張單。</li>
        <li>美股 QQQ 要另外開複委託或美股券商帳戶，是選做的，沒有也沒關係。</li>
      </ul>
    </details>
    <details class="card help">
      <summary>怎麼下單？</summary>
      <ul>
        <li>買賣訊號都用收盤價算，<b>隔天才下單</b>。每張卡片都寫好了要下哪幾張單、什麼時間、價格填多少，照著做就好。</li>
        <li><b>整股</b>（1,000 股的倍數）8:30 到 9:00 就能先掛單；<b>零股</b>（不到 1,000 股的部分）要 9:00 以後用「盤中零股」下，只能掛限價。例如「2 張＋零股 692 股」就是兩張單。</li>
        <li><b>賣</b>：限價填「收盤價減約 2%」，確保賣掉，成交還是照當時的市價。開盤後還沒賣掉，整股改市價、零股改成當時的買價。</li>
        <li>0050、00631L 網站不出買賣卡：上面只寫 ETF 換檔規則現在的狀態，不是對你真錢的建議。</li>
        <li>停損是看「收盤價」：收盤跌破，網站隔天提醒你賣。隔天開盤如果跳空大跌，實際虧的會比停損價多。</li>
        <li>券商顯示成交後才按「我買了」「我賣了」，照成交回報填股數和價格。網站才會知道你手上有什麼，該賣的時候提醒你。</li>
        <li>美股 QQQ 要用複委託或美股券商帳戶買，開盤是台北時間晚上。</li>
      </ul>
    </details>
    <details class="card help">
      <summary>看不懂的詞</summary>
      <dl>
        <dt>加權指數</dt><dd>台灣上市股票整體的指數，可以想成「台股大盤」。</dd>
        <dt>ETF 換檔規則</dt><dd>跟著 200 日線換檔的規則：加權在 200 日線上 2% 以上是進場狀態（規則拿 00631L），下 2% 以下是出場狀態（規則拿 0050），中間不換。網站只顯示規則的狀態，不對你真錢的 0050／00631L 出買賣卡。</dd>
        <dt>一直拿 0050</dt><dd>不管規則怎麼換都拿著的 0050，讓起伏小一點。</dd>
        <dt>配法</dt><dd>網站算回測和風險數字時，假設兩份各佔多少。現在照一半一半算；這不是給你真錢的比例建議，比例 1 月由你選。</dd>
        <dt>長期、量化</dt><dd>長期＝一直拿著、不看訊號的那份；量化＝照規則買賣的那份。兩份分開看。</dd>
        <dt>回測</dt><dd>拿過去的股價，照同樣的規則從頭算一遍會怎樣。只能看出規則以前表現如何，不保證以後一樣。</dd>
        <dt>200 日線</dt><dd>過去 200 個交易日（大約一年）收盤價的平均。指數在它上面，通常代表長期往上。</dd>
        <dt>緩衝帶</dt><dd>離 200 日線台股 2%、美股 1% 以內，訊號先不換，避免來回買賣。</dd>
        <dt>20 日線</dt><dd>過去 20 個交易日（大約一個月）的平均價。個股收盤跌破就賣（有些買點用 50 日線，該賣時的提醒會寫是哪一條）。</dd>
        <dt>0050</dt><dd>元大台灣50，一次買進台灣市值最大的 50 家公司。</dd>
        <dt>00631L</dt><dd>元大台灣50正2，每天漲跌約是 0050 的兩倍（兩倍槓桿）。賺得快也虧得快，一天跌 20% 發生過；連續上下震盪時還會慢慢虧損。第一次買要先在券商簽風險預告書。</dd>
        <dt>QQQ</dt><dd>追蹤美國那斯達克 100 指數的 ETF，主要是大型科技股。</dd>
        <dt>停損價</dt><dd>收盤跌到這裡就賣，用來限制一檔大約虧多少。隔天跳空大跌時，實際會虧得更多。</dd>
        <dt>張、零股</dt><dd>1 張＝1,000 股；不到 1,000 股叫零股。</dd>
        <dt>複委託</dt><dd>透過台灣的券商買美國股票。</dd>
        <dt>觸價單</dt><dd>先設好價格，市場價格碰到時券商才自動送出的單。</dd>
        <dt>限價單</dt><dd>自己定最高願意出的價錢，市場價比它高就不會成交。</dd>
        <dt>除息</dt><dd>公司發現金股利那天，股價會少掉股利那麼多，不是真的跌。網站的停損會跟著調。</dd>
      </dl>
    </details>
  </template>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import DistanceBar from "../components/DistanceBar.vue";
import { api, getToday, money, pct, price, sign } from "../api.js";
import { todayTaipei, twDay, twSession, usSession } from "../when.js";
import { loadSettings, normDiscount, settings, sharesFor } from "../settings.js";
import { addPnl, recordSale } from "../sell.js";
import { stockLimit, buySteps, lotsText, sellSteps } from "../orders.js";
import { paperPatternText, splitStockPicks, stocksPlanNote } from "../picks.js";
import {
  LEGACY_SEEN, PLAN_W, decisionsView, dropRealMoneyEtf, etfRuleCard, planInfo, planKey, realMoneyLine,
  registerDoneConfirm, registerState, registerText, twRuleWord,
} from "../site.js";
import PLAN_STATS from "../plans.json";

const ETFS = new Set(["0050", "00631L"]);
// 配法（PLAN_W 在 site.js）：只是網站算回測和風險數字的假設，唯讀；比例 1 月由使用者選
// 協調者裁定（12/21）：0050／00631L 不出任何買賣卡，賣出卡、買進卡最後都過 site.js dropRealMoneyEtf
const STOCK_W = 0.06;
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
const tradesFailed = ref("");
const sellForm = ref({}); // 每張賣出卡片自己的「賣了幾股、多少錢」，一開始是空的，照券商成交回報填

// 本金、配法：存在網站上（settings.js），換裝置也一樣
const field = (k) => computed({ get: () => settings[k] ?? "", set: (v) => { settings[k] = v === "" || v == null ? null : Number(v); } });
const capital = field("capital");
const usCapital = field("capital_us");
const feeDiscount = computed({ get: () => settings.fee_discount ?? "", set: (v) => { const x = normDiscount(v); if (x) settings.fee_discount = x; } });
// 配法唯讀：網站上不能再選（比例 1 月由使用者選，問卷第 5 題）
const plan = computed(() => planKey(settings.plan));
const planNow = computed(() => planInfo(settings.plan, data.value?.plan_names || {}, settings.plan_note));
const W = computed(() => PLAN_W[plan.value]);
const stocksOn = computed(() => plan.value === "stocks");
const months = (days) => Math.round(days / 30.4);
const planText = computed(() => {
  const w = W.value;
  if (plan.value === "stocks") return `網站算數字時：七成照 ETF 換檔規則；個股每檔約 6%，最多 5 檔。${liveStockPatterns.value ? "" : "現在沒有照規則每天算的個股型態，網站不會叫你買個股。"}`;
  if (!w.base) return "網站算數字時：全部照 ETF 換檔規則。";
  return `網站算數字時：${Math.round(w.rule * 10)} 成照 ETF 換檔規則、${Math.round(w.base * 10)} 成一直拿 0050（模擬裡每年 1 月調回）。`;
});
// 現況配法的回測數字（plans.json）：標明是修正前的算法
const backtestSource = computed(() => data.value?.sources?.backtest?.text || "回測數字是用修正前的算法算的，1 月重新驗證後更新。");
const planStat = computed(() => {
  const p = PLAN_STATS.plans[plan.value];
  if (!p) return "";
  return `回測每年平均 ${pct(p.all.cagr, 0)}；最慘從高點跌 ${(Math.abs(p.all.max_drawdown) * 100).toFixed(0)}%，${p.worst_year.year} 年整年 ${pct(p.worst_year.return, 0)}，最久 ${months(p.longest_underwater_days)} 個月沒回到高點（資料到 ${p.data_through}）。${backtestSource.value}`;
});
const ruleMismatch = computed(() => !!(data.value?.core?.rule_id && PLAN_STATS.rule_id && data.value.core.rule_id !== PLAN_STATS.rule_id));
const cap = computed(() => Number(capital.value) || 0);
const usCap = computed(() => Number(usCapital.value) || 0);

async function load(fresh = false) {
  loading.value = true;
  error.value = "";
  const [t, h, tr] = await Promise.allSettled([getToday(fresh), api.get("/holdings"), api.get("/trades"), loadSettings(fresh)]);
  trades.value = tr.status === "fulfilled" ? tr.value : [];
  // 讀不到賣出紀錄：已經賣掉的合計先不算
  tradesFailed.value = tr.status !== "fulfilled" ? tr.reason.message : "";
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
// 下單那一天（不含時間，時間寫在每一張單上）；資料停了，賣的照樣是「下一個交易日」
const twNext = computed(() => (twStale.value ? "下一個交易日" : twDay(data.value?.date, cal.value.tw_holidays)));
const usSellWhen = computed(() => (usStale.value ? "資料停在舊的那天，但該賣的照樣賣，下一個交易日開盤" : usWhen.value));

const timeOf = (iso) => new Date(iso).toLocaleString("zh-TW", { timeZone: "Asia/Taipei", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
const banners = computed(() => {
  const d = data.value;
  const out = [];
  if (d?.notice?.text) {
    out.push(`${d.notice.text}${d.ready ? `現在看到的是 ${shortDate(d.date)} 收盤的資料。` : ""}已經該賣的照樣會提醒。`);
  } else if (d?.ready && (d.stale || twFailed.value)) {
    out.push(`台股${twFailed.value ? `每天的更新沒跑完（${timeOf(twFailed.value)}）` : "每天的更新好像停了"}：現在看到的是 ${shortDate(d.date)} 收盤的資料，最新應該是 ${shortDate(d.expected)}。要買的先等；已經該賣的照樣賣。晚上 8 點以後再打開看看。${cal.value.tw_known === false ? "（網站還不知道今年的國定假日，如果剛好放假就不用管這段。）" : ""}`);
  }
  if (tradesFailed.value) out.push(`讀不到你的賣出紀錄（${tradesFailed.value}），已經賣掉的合計先不算，過幾分鐘重新整理。`);
  const u = d?.us;
  if (u && (u.stale || usFailed.value)) {
    out.push(`美股${usFailed.value ? `的更新沒跑完（${timeOf(usFailed.value)}）` : "的更新好像停了"}：現在看到的是 ${shortDate(u.date)} 收盤的資料，最新應該是 ${shortDate(u.expected)}。要買的先等；已經該賣的照樣賣。早上 7 點以後再打開看看。`);
  }
  return out;
});
// 最近 30 個交易日來回換了 2 次以上：在界線附近打轉，提醒一下（規則照做，只是會多付一點手續費）
const whipsaw = computed(() => {
  const sw = data.value?.core?.switches_30d || [];
  return sw.length >= 2 ? `最近 30 個交易日規則換了 ${sw.length} 次（${sw.map((x) => `${shortDate(x.date)} 換 ${x.to}`).join("、")}）。加權在界線附近來回時就會這樣，照做會多付一點手續費，回測也算進去了，不用自己猜方向。` : "";
});
const notes = computed(() => [...(data.value?.health?.notes || []), ...(data.value?.us?.health?.notes || [])]);

// ---------- 持倉 ----------
const twHold = computed(() => holdings.value.filter((h) => h.market !== "us"));
const usHold = computed(() => holdings.value.filter((h) => h.market === "us"));
const heldStockIds = computed(() => new Set(twHold.value.filter((h) => !ETFS.has(h.stock_id)).map((h) => h.stock_id)));
// 今天要賣掉的個股不佔名額（回測也是同一天空出位置）
const sellingIds = computed(() => new Set((data.value?.alerts || []).filter((a) => !ETFS.has(a.stock_id)).map((a) => a.stock_id)));
const heldStockCount = computed(() => [...heldStockIds.value].filter((id) => !sellingIds.value.has(id)).length);
const slotsLeft = computed(() => (stocksOn.value ? Math.max(0, MAX_STOCKS - heldStockCount.value) : 0));
// 用買進成本算「已經投入多少」
const costOf = (h) => h.shares * (h.cost ?? h.close ?? 0);
const sum = (xs) => xs.reduce((a, b) => a + b, 0);

// ---------- ETF 換檔規則的狀態（只是資訊） ----------
const T = computed(() => data.value?.core?.target ?? data.value?.detail?.etf_target ?? null);
const rule = computed(() => etfRuleCard(data.value?.etf_rule, T.value, data.value?.ready ? data.value.date : null));
// 代定事項（頁首、各項、真錢那句）：API 讀不到就用 site.js 內建的
const decide = computed(() => decisionsView(data.value?.decisions));
// 台股持倉沒登記完（只看台股 ETF＋個股；按「台股都登記完了」之前都算沒登記完）：先登記，不出買單
const registerKind = computed(() => registerState({ holdings: holdings.value, done: settings.holdings_done === true }));
const register = computed(() => registerKind.value !== null);
function markRegistered() {
  if (window.confirm(registerDoneConfirm(twHold.value.length))) settings.holdings_done = true;
}

// ---------- 要賣 ----------
const sellCards = computed(() => {
  const d = data.value;
  if (!d) return [];
  const out = [];
  // 個股和美股的賣出提醒照網站算的；0050／00631L 不出（後端也不再發，這裡和最後的 dropRealMoneyEtf 再擋兩次）
  const byId = Object.fromEntries(holdings.value.map((h) => [h.id, h]));
  for (const a of d.alerts || []) {
    const us = a.market === "us";
    const held = byId[a.holding_id]?.shares;
    out.push({ key: `s${a.holding_id}`, kind: "alert", holding_id: a.holding_id, stock_id: a.stock_id, name: a.name, market: us ? "us" : "tw",
      shares: held, close: a.close, pnl: a.pnl, why: a.messages.join("；"),
      steps: us ? [`${usSellWhen.value}・限價掛比現價低一點，確保賣掉。`] : sellSteps({ id: a.stock_id, shares: held, close: a.close, day: twNext.value }) });
  }
  return dropRealMoneyEtf(out);
});

// ---------- 要買 ----------
// 個股候選照型態的狀態分開（狀態從 API 的 patterns 來，後端照 status.py 算）：
// 實際下單的才做成買進卡片；模擬實驗的只列在「模擬帳戶今天照跑的訊號」，不論選哪個配法都不給股數和「我買了」
const stockSplit = computed(() => splitStockPicks(data.value?.picks, data.value?.patterns));
const liveStockPatterns = computed(() => (data.value?.patterns || []).some((p) => p.status === "live"));
const stocksNote = computed(() => stocksPlanNote(data.value?.patterns));
const paperSignals = computed(() => stockSplit.value.paper);
const unknownPicks = computed(() => stockSplit.value.unknown);
const patternLine = computed(() => {
  const live = (data.value?.patterns || []).filter((p) => p.status === "live").map((p) => p.name);
  return live.length ? `個股候選用照規則每天算的型態：${live.join("、")}。` : "";
});
const paperNote = computed(() => {
  const what = paperPatternText(data.value?.patterns);
  return `${what ? `這些來自模擬實驗中的型態：${what}。` : ""}只在模擬帳戶裡照跑，還沒過 6 個月的前瞻檢驗，網站不叫你買，所以不算股數。你手上已經有的持股，該賣的時候上面「要賣」照樣會提醒。`;
});
const pickedStocks = computed(() => stockSplit.value.live.filter((p) => !heldStockIds.value.has(p.stock_id)));
const extraPicks = computed(() => pickedStocks.value.slice(slotsLeft.value));

const buys = computed(() => {
  const d = data.value;
  if (!d || register.value) return [];
  const rows = [];
  // 美股：狀態是持有、手上還沒有 QQQ 就要買（不只轉強那一天）
  const u = d.us;
  const holdsQqq = usHold.value.some((h) => QQQ_FAMILY.has(h.stock_id));
  if (u && u.on && !holdsQqq && u.detail?.qqq) {
    const p = u.detail.qqq;
    rows.push({ key: "us-qqq", stock_id: "QQQ", name: "那斯達克 100", market: "us", kind: "etf",
      reason: u.detail.changed ? u.summary : "QQQ 在 200 日線上，規則是持有 QQQ，你手上還沒有。",
      optional: !(usCap.value > 0),
      close: p, stop: null, shares: usCap.value > 0 ? Math.floor(Math.max(0, usCap.value - sum(usHold.value.map(costOf))) / (p * 1.02)) : null,
      to: "/details?stock=QQQ" });
  }
  for (const p of pickedStocks.value.slice(0, slotsLeft.value)) {
    rows.push({ key: `p${p.stock_id}`, stock_id: p.stock_id, name: p.name, market: "tw", kind: "stock",
      reason: p.reason, close: p.close, stop: p.stop, shares: cap.value > 0 && p.close ? sharesFor(cap.value * STOCK_W, stockLimit(p.stock_id, p.close)) : null,
      to: `/details?stock=${p.stock_id}` });
  }
  return dropRealMoneyEtf(rows);
});
// 個股理由都一樣時（通常是同一個型態），寫一次就好，清單短一點
const sharedReason = computed(() => {
  const st = buys.value.filter((b) => b.kind === "stock" && b.market === "tw");
  return st.length > 1 && st.every((b) => b.reason === st[0].reason) ? { n: st.length, text: st[0].reason } : null;
});
const mustBuys = computed(() => buys.value.filter((b) => !b.optional && b.shares > 0));

function size(b) {
  if (b.shares == null) return b.market === "us" ? "選做：要先有複委託或美股帳戶。填下面的美股本金才算得出股數。" : "先在下面填台股本金，才算得出要買多少，今天先不要下單。";
  if (b.shares < 1) return "本金不夠買 1 股";
  if (b.market === "us") return `買 ${money(b.shares)} 股（約 US$${money(b.shares * b.close)}）`;
  return `買 ${lotsText(b.shares)}（約 NT$${money(b.shares * b.close)}）`;
}
// 一張一張單怎麼下（整股、零股分開；限價對齊升降單位）
function steps(b) {
  if (!(b.shares > 0)) return [];
  if (b.market === "us") return [`${usWhen.value}・限價填 ${price(b.close * 1.02)}（收盤價加 2%），沒買到隔天開盤直接買。`];
  if (twStale.value) return ["資料還沒更新，先別買。"];
  return buySteps({ id: b.stock_id, shares: b.shares, close: b.close, etf: !!b.etf, day: twNext.value, same: b.same, stop: b.stop, fixed: b.fixed });
}

// ---------- 剩下多少錢 ----------
const twLeft = computed(() => {
  if (!(cap.value > 0)) return "";
  if (register.value) return "台股：持倉還沒登記完，網站算不出已經買了多少，先照上面登記你券商裡的庫存。";
  const invested = sum(twHold.value.map(costOf));
  const now = sum(buys.value.filter((b) => b.market === "tw" && b.shares > 0 && !b.funded).map((b) => b.shares * b.close));
  const left = cap.value - invested - now;
  if (left < 0) return now ? `台股：已經買進約 NT$${money(invested)}（照買進成本算），加上這次要買的，超過本金約 NT$${money(-left)}。超過的部分先不要買。` : `台股：已經買進約 NT$${money(invested)}（照買進成本算），比本金多，不用再買。`;
  const funded = buys.value.find((b) => b.funded && b.shares > 0);
  if (funded && !now) return `台股：已經買進約 NT$${money(invested)}（照買進成本算）。上面買 ${funded.stock_id} 的錢是賣掉換來的，不用另外拿錢。`;
  if (!now && left <= cap.value * 0.05) return `台股：已經買進約 NT$${money(invested)}（照買進成本算），本金差不多都用上了。`;
  if (!now) return `台股：已經買進約 NT$${money(invested)}（照買進成本算）。`;
  return `台股：已經買進約 NT$${money(invested)}（照買進成本算），這次個股要另外拿錢買約 NT$${money(now)}。`;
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
  const base = `先想清楚：照回測，這個配法最慘曾經從高點跌掉 ${(dd * 100).toFixed(0)}%，${p.worst_year.year} 年整年 ${pct(p.worst_year.return, 0)}，最久大約 ${months(p.longest_underwater_days)} 個月才回到之前的高點。${recent}`;
  const m = cap.value > 0 ? `以台股本金 NT$${money(cap.value)} 來說，帳面一度少掉 NT$${money(cap.value * dd)} 是可能的。` : "只放跌掉也不會影響生活的錢。";
  return `${base}${m}（回測＝拿過去的股價照規則算一遍，不保證以後一樣。${backtestSource.value}）`;
});

// ---------- 按鈕 ----------
function markBought(b) {
  router.push({ path: "/holdings", query: { add: b.stock_id, shares: b.shares > 0 ? b.shares : undefined,
    cost: b.close ?? undefined, stop: b.stop ?? undefined } });
}
function openSell(s) {
  sellForm.value = { ...sellForm.value, [s.key]: { shares: null, price: null } };
}
function closeSell(key) {
  const { [key]: _, ...rest } = sellForm.value;
  sellForm.value = rest;
}
// 先賣舊的：一次賣的股數拆到每一筆持倉
function splitFifo(lots, n) {
  const out = [];
  for (const h of lots) {
    if (n <= 0) break;
    const k = Math.min(h.shares, n);
    out.push({ holdingId: h.id, shares: k });
    n -= k;
  }
  return out;
}
async function markSold(s) {
  const f = sellForm.value[s.key];
  if (!(f?.shares > 0) || !(f?.price > 0)) { alert("填賣了幾股和成交價（照券商的成交回報）"); return; }
  const max = s.lots ? sum(s.lots.map((h) => h.shares)) : s.shares;
  if (f.shares > max) { alert(`你登記的持倉只有 ${money(max)} 股`); return; }
  if (f.shares > s.shares && !confirm(`這張卡片只要你賣 ${money(s.shares)} 股，你填了 ${money(f.shares)} 股。確定是賣了這麼多？`)) return;
  if (s.close && Math.abs(f.price / s.close - 1) > 0.1 && !confirm(`成交價 ${f.price} 和收盤價 ${s.close} 差了一成以上，確定沒打錯？`)) return;
  busy.value = true;
  const parts = s.lots ? splitFifo(s.lots, f.shares) : [{ holdingId: s.holding_id, shares: f.shares }];
  let pnl = 0, market = s.market, ok = 0;
  try {
    for (const p of parts) {
      const r = await recordSale({ holdingId: p.holdingId, stockId: s.stock_id, shares: p.shares, price: f.price, soldOn: todayTaipei() });
      pnl += r.pnl || 0; market = r.market; ok += p.shares;
    }
    closeSell(s.key);
    done.value = { text: `記好了：賣了 ${s.stock_id} ${money(ok)} 股，${pnl >= 0 ? "賺" : "賠"} ${market === "us" ? "US$" : "NT$"}${money(Math.abs(pnl))}${market === "us" ? "" : "（已扣手續費和證交稅）"}。`, pnl, market, kind: s.kind };
  } catch (e) {
    alert(ok ? `記到一半：${money(ok)} 股記好了，剩下的沒記成功（${e.message}）。重新整理後再記剩下的。` : `沒記成功：${e.message}`);
  }
  busy.value = false;
  await load(true);
}
// 記完賣出：問要不要把賺賠算進本金（不算，下次會用原本的本金算還能買多少）
const done = ref(null);
const pnlAsk = computed(() => {
  const x = done.value;
  if (!x || !x.pnl) return null;
  const c = x.market === "us" ? usCap.value : cap.value;
  if (!(c > 0)) return null;
  return { from: c, to: Math.round(c + x.pnl), unit: x.market === "us" ? "US$" : "NT$", label: x.market === "us" ? "美股本金" : "台股本金" };
});
function takePnl(yes) {
  if (yes && done.value) addPnl(done.value.market, done.value.pnl);
  done.value = { ...done.value, pnl: 0, text: `${done.value.text}${yes ? "本金改好了。" : "本金不變。"}` };
}
function seenLegacyPlan() { settings.plan_note = LEGACY_SEEN; }

const taskCount = computed(() => sellCards.value.length + mustBuys.value.length);
const headline = computed(() => {
  const d = data.value;
  if (!d.ready && !d.us) return "還沒有資料";
  if (register.value) return registerKind.value === "partial" ? "台股登記完了嗎？" : "先登記你券商裡現在有的股票";
  if (twStale.value) return d.notice ? "資料更新暫停到 1 月" : "資料沒有更新";
  const n = taskCount.value;
  if (!(cap.value > 0) && !n) return "先填台股本金，今天先不要下單";
  return n ? `今天要做 ${n} 件事` : "今天不用動";
});
const subline = computed(() => {
  if (!data.value.ready) return data.value.message;
  if (register.value) return "台股持倉登記完之前，不會算要買什麼。";
  if (twStale.value) return data.value.notice ? "這段期間不會有新的訊號，下面是最後一次更新的資料，先別照著下單" : "下面的清單是舊的，先別照著下單";
  const parts = [];
  if (sellCards.value.length) parts.push(`賣 ${sellCards.value.length} 檔`);
  if (mustBuys.value.length) parts.push(`買 ${mustBuys.value.length} 檔`);
  if (!(cap.value > 0)) parts.push("本金填好才算得出要買多少");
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
    const ruleText = `規則：加權在 200 日線上 2% 以上是進場狀態（規則拿 00631L）、下 2% 以下是出場狀態（規則拿 0050），中間不換${d.core?.rule_id ? `（規則版本 ${d.core.rule_id}）` : ""}。`;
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
.steps { margin: 8px 0 0; padding-left: 1.3em; line-height: 1.55; font-size: 0.88rem; }
.steps li + li { margin-top: 4px; }
.money { display: grid; gap: 10px; }
.capital { display: flex; align-items: center; gap: 8px; font-size: 0.9rem; }
.capital > span:first-child { width: 5em; flex: none; }
.capital input { flex: 1; min-width: 0; max-width: 220px; }
.check { display: flex; align-items: center; gap: 8px; font-size: 0.9rem; }
.check input { width: auto; }
.plan { margin: 0; line-height: 1.5; font-size: 0.85rem; }
.plans { border: 0; padding: 0; margin: 0; display: grid; gap: 8px; }
.plans legend { font-size: 0.9rem; margin-bottom: 4px; }
.planopt { display: flex; gap: 8px; align-items: flex-start; font-size: 0.9rem; line-height: 1.4; }
.planopt input { width: auto; margin-top: 3px; }
.stat { display: block; font-size: 0.8rem; line-height: 1.45; }
.plans .legend { font-size: 0.9rem; }
.realmoney { border-top: 1px solid var(--line); padding-top: 10px; display: grid; gap: 4px; }
.realmoney .chip { justify-self: start; }
h2.inline { margin: 0 0 6px; }
.help summary, .notes summary { cursor: pointer; font-weight: 600; }
.help ul { margin: 10px 0 0; padding-left: 1.2em; line-height: 1.6; font-size: 0.92rem; }
.help dl { margin: 10px 0 0; font-size: 0.92rem; line-height: 1.5; }
.help dt { font-weight: 600; margin-top: 8px; }
.help dd { margin: 2px 0 0; color: var(--muted); }
.notes ul { margin: 8px 0 0; padding-left: 1.2em; font-size: 0.82rem; }
</style>
