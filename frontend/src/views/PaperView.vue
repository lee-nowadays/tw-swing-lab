<template>
  <MeTabs />
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="paper">
    <header class="head">
      <h1>模擬帳戶</h1>
      <p class="muted">網站每天收盤後照規則自己下單，扣手續費和稅，不動真錢。</p>
    </header>

    <!-- 狀態卡：第幾輪、哪天開始、每個帳戶現在賺賠多少（使用者 12/22：看不出有沒有開始、也沒有損益） -->
    <div class="card status">
      <NButton v-if="!setupOpen" size="small" secondary class="setbtn top" @click="setupOpen = true">改開始日期或本金</NButton>
      <!-- 設定放在最上面（使用者 12/22）：從哪天開始、多少本金 -->
      <form v-if="setupOpen" class="setup" @submit.prevent="restart">
        <label>從哪天開始
          <NDatePicker v-model:formatted-value="startOn" value-format="yyyy-MM-dd" type="date" clearable :input-readonly="true"
            :is-date-disabled="badStart" placeholder="空白＝下一個交易日" /></label>
        <label>本金
          <NInputNumber v-model:value="capNum" :show-button="false" :min="100000" :max="100000000" :format="fmtMoney" :parse="parseMoney"
            :input-props="{ inputmode: 'numeric', 'aria-label': '本金' }"><template #prefix>NT$</template></NInputNumber></label>
        <div class="setbtns">
          <NButton type="primary" attr-type="submit" :loading="saving">用這個設定重新開始</NButton>
          <NButton @click="setupOpen = false">取消</NButton>
        </div>
        <p class="muted small">選過去的日子，下次每天更新（交易日 18:30）會從那天照規則重算到最新；空白就從下一個交易日開始。舊的一輪留在資料庫，不再顯示。</p>
        <p v-if="saveMsg" class="small" :class="{ error: saveErr }">{{ saveMsg }}</p>
      </form>
      <template v-if="!started">
        <strong>第 {{ d.config.round }} 輪還沒開始</strong>
        <p>下一個交易日 18:30 收盤後第一次排單，再下一個交易日開盤成交。本金 {{ wan(d.config.capital) }} 萬，{{ choices.length }} 個帳戶加上一直拿 0050 的對照帳戶同一天開始。</p>
      </template>
      <template v-else>
        <strong>第 {{ d.config.round }} 輪・{{ md(started) }} 開始・本金 {{ wan(d.config.capital) }} 萬</strong>
        <table class="stbl">
          <thead><tr><th>帳戶</th><th>賺賠</th><th>報酬</th><th>比 0050</th></tr></thead>
          <tbody>
            <tr v-for="a in statusRows" :key="a.id" :class="{ sel: a.id === main }" @click="!a.benchmark && (choose(a.id), foldOpen = true)">
              <td>{{ a.name }}</td>
              <td class="num" :class="sign(a.pnl)">{{ signed(a.pnl) }}</td>
              <td class="num" :class="sign(a.return)">{{ pct(a.return, 2) }}</td>
              <td class="num" :class="sign(a.vs)">{{ a.benchmark ? "基準" : a.vs == null ? "—" : `${a.vs > 0 ? "+" : ""}${(a.vs * 100).toFixed(2)} 點` }}</td>
            </tr>
          </tbody>
        </table>
      </template>
      <p v-if="d.data_date" class="muted small">資料到 {{ md(d.data_date) }} 收盤<template v-if="behind">，應該要有 {{ md(fresh.expected) }} 的資料，還沒更新到</template>。</p>
    </div>

    <div v-if="d.error" class="banner">{{ d.error.date }} 的模擬帳戶沒更新成功，數字停在上一次。</div>

    <!-- 一個帳戶的細節（持股、排好的單、成交）收起來；最上面的狀態卡已經有每個帳戶賺賠（設計審查 12） -->
    <details class="card fold" :open="foldOpen" @toggle="foldOpen = $event.target.open">
      <summary>看一個帳戶的持股、排好的單和成交</summary>
    <nav class="plans" aria-label="配法">
      <button v-for="a in choices" :key="a.id" :class="{ on: a.id === main }" :aria-pressed="a.id === main" @click="choose(a.id)">
        <span class="pn">{{ a.name }}</span>
        <span v-if="a.return != null" class="num" :class="sign(a.return)">{{ pct(a.return) }}</span>
        <span v-if="a.same_as" class="twin">持股同「{{ nameOf(a.same_as) }}」</span>
      </button>
    </nav>

    <!-- 還沒開始時上面的狀態卡已經說了 -->
    <template v-if="acc?.started_on">
      <p v-if="acc.ledger?.text" class="card muted twin-note"><strong>帳本切換日</strong>：{{ acc.ledger.text }}</p>
      <p v-if="acc.same_as" class="card muted twin-note">現在「{{ acc.name }}」的持股和現金比例跟「{{ nameOf(acc.same_as) }}」一樣（例如規則拿 0050 時，一半一半就等於全部拿 0050），接下來兩個帳戶的數字會一起動（過去的報酬可能不同）。</p>
      <div class="tiles">
        <div class="tile">
          <div class="k">現在淨值</div>
          <div class="v num">{{ wan(acc.equity, 1) }} 萬</div>
          <div class="d"><span :class="sign(acc.return)">{{ pct(acc.return, 2) }}</span>・{{ md(acc.started_on) }} 開始，本金 {{ wan(acc.capital) }} 萬</div>
        </div>
        <div class="tile">
          <div class="k">一直拿 0050</div>
          <div class="v num" :class="sign(bench?.return)">{{ pct(bench?.return, 2) }}</div>
          <div class="d">同一天、同樣本金開始</div>
        </div>
        <div class="tile">
          <div class="k">比 0050</div>
          <div class="v num" :class="sign(diff)">{{ diff == null ? "—" : `${diff > 0 ? "+" : ""}${(diff * 100).toFixed(2)} 點` }}</div>
          <div class="d">{{ diff == null ? "" : diff > 0.0005 ? "目前贏" : diff < -0.0005 ? "目前輸" : "差不多" }}・資料到 {{ md(det?.date) }}</div>
        </div>
      </div>

      <h2>{{ nextDay ? `${nextDay} 開盤` : "下個交易日開盤" }} <span class="count">收盤後自動排好的單</span></h2>
      <div class="card">
        <p v-if="!det.orders.length" class="muted none">不用動，照現在的部位拿著。</p>
        <div v-for="(o, k) in det.orders" :key="k" class="row">
          <div class="line">
            <span class="chip" :class="o.side">{{ o.side === "buy" ? "買" : "賣" }}</span>
            <RouterLink :to="`/stock/${o.stock_id}`" class="sid">{{ o.stock_id }} {{ o.name }}</RouterLink>
            <span class="amt num">{{ orderAmount(o) }}</span>
          </div>
          <div class="why">{{ o.reason }}<span class="sl">・{{ o.sleeve }}</span></div>
        </div>
      </div>

      <template v-if="series.length">
        <h2>淨值走勢</h2>
        <div class="card">
          <div class="muted small">藍線：{{ acc.name }}　灰線：一直拿 0050</div>
          <LineChart :series="series" :height="200" money />
        </div>
      </template>

      <h2>持倉 <span class="count">{{ md(det.date) }} 收盤</span></h2>
      <div class="card">
        <div v-for="p in det.positions" :key="p.stock_id" class="row">
          <div class="line">
            <RouterLink :to="`/stock/${p.stock_id}`" class="sid">{{ p.stock_id }} {{ p.name }}</RouterLink>
            <span class="amt num">{{ money(p.value) }}</span>
          </div>
          <div class="meta">
            <span>{{ money(p.shares) }} 股・成本 {{ price(p.cost) }}・現價 {{ price(p.close) }}</span>
            <span class="num" :class="sign(p.pnl_pct)">{{ signed(p.pnl) }}（{{ pct(p.pnl_pct) }}）</span>
          </div>
          <div class="meta muted">
            <span>{{ p.sleeves.join("、") }}・占 {{ pct0(p.weight) }}<template v-if="p.stop">・停損 {{ price(p.stop) }}</template></span>
            <span>{{ md(p.entry_date) }} 買</span>
          </div>
        </div>
        <div class="row">
          <div class="line"><span class="sid plain">現金</span><span class="amt num">{{ money(det.cash) }}</span></div>
          <div class="meta muted"><span>占 {{ pct0(det.cash / det.equity) }}</span></div>
        </div>
      </div>

      <h2>成交紀錄 <span class="count">{{ det.trade_count }} 筆・手續費和稅 {{ money(det.fees_total) }} 元<template v-if="det.dividends_total">・股利 {{ money(det.dividends_total) }} 元</template></span></h2>
      <div class="card">
        <p v-if="!det.trades.length" class="muted none">還沒有成交。第一筆會在開始後的下一個交易日開盤。</p>
        <template v-for="(g, k) in shownDays" :key="g.date">
          <div class="day" :class="{ first: k === 0 }">{{ md(g.date) }}</div>
          <div v-for="t in g.trades" :key="t.id" class="row">
            <div class="line">
              <span class="chip" :class="t.side">{{ SIDE[t.side] || t.side }}</span>
              <RouterLink :to="`/stock/${t.stock_id}`" class="sid">{{ t.stock_id }} {{ t.name }}</RouterLink>
              <span v-if="t.side === 'sell'" class="amt num" :class="sign(t.pnl)">{{ signed(t.pnl) }}</span>
              <span v-else-if="t.side === 'dividend'" class="amt num">+{{ money(t.pnl) }}</span>
            </div>
            <div v-if="t.side === 'buy' || t.side === 'sell'" class="meta">
              <span>{{ money(t.shares) }} 股 × {{ price(t.price) }} = {{ money(t.shares * t.price) }}</span>
              <span class="muted">費用 {{ money(t.fee) }}</span>
            </div>
            <div class="why">{{ t.reason }}<span v-if="t.sleeve" class="sl">・{{ t.sleeve }}</span></div>
          </div>
        </template>
        <NButton v-if="tradeDays.length > shownDays.length" block secondary class="more" @click="allDays = true">看更早的 {{ tradeDays.length - shownDays.length }} 天</NButton>
      </div>

      <template v-if="(det.skipped || []).length">
        <h2>沒成交 <span class="count">{{ det.skipped.length }} 筆・排了單但沒買到或沒賣掉</span></h2>
        <div class="card">
          <div v-for="(x, k) in shownSkipped" :key="k" class="row">
            <div class="line">
              <span class="day-s">{{ md(x.date) }}</span>
              <RouterLink :to="`/stock/${x.stock_id}`" class="sid">{{ x.stock_id }} {{ x.name }}</RouterLink>
            </div>
            <div class="why">{{ x.reason }}<span v-if="x.sleeve" class="sl">・{{ x.sleeve }}</span></div>
          </div>
          <NButton v-if="det.skipped.length > shownSkipped.length" block secondary class="more" @click="allSkipped = true">看全部 {{ det.skipped.length }} 筆</NButton>
        </div>
      </template>
    </template>
    </details>

    <details class="card fold">
      <summary>每個帳戶的回測數字</summary>
    <h2>{{ d.accounts.length }} 個帳戶一起跑 <span class="count">點一個看細節</span></h2>
    <div class="card list">
      <div v-for="g in groups" :key="g.rep.id" class="grp">
        <button class="prow" :class="{ sel: g.rep.id === main }" :disabled="g.rep.benchmark" @click="choose(g.rep.id)">
          <span class="pname">{{ g.rep.name }}<span v-if="g.rep.benchmark" class="muted">（基準）</span>
            <span v-if="g.rep.experiment" class="muted bt">模擬實驗：{{ deadlineText(g.rep.experiment) }}</span>
            <span class="muted bt" v-if="plansBt[g.rep.id]">回測每年平均 {{ pct(plansBt[g.rep.id].all?.cagr) }}、最慘跌幅 {{ pct(plansBt[g.rep.id].all?.max_drawdown, 0) }}{{ btTag }}</span>
            <span v-for="r in refLines(g.rep)" :key="r.name" class="muted bt">對照線：{{ r.name }}（帳戶已拿掉）回測每年平均 {{ pct(r.all?.cagr) }}、最慘跌幅 {{ pct(r.all?.max_drawdown, 0) }}{{ btTag }}</span>
          </span>
          <span class="num" :class="sign(g.rep.return)">{{ pct(g.rep.return, 2) }}</span>
        </button>
        <!-- 持股和現金比例一樣的帳戶併在一起，不另外畫一整列 -->
        <div v-if="g.twins.length" class="twins">
          <span class="muted">現在持股和它一樣：</span>
          <NButton v-for="t in g.twins" :key="t.id" text :type="t.id === main ? 'primary' : 'default'" @click="choose(t.id)">
            {{ t.name }}<template v-if="t.return != null">（<span :class="sign(t.return)">{{ pct(t.return, 2) }}</span>）</template></NButton>
        </div>
      </div>
    </div>
    <p class="muted note">{{ acc?.description }}。<template v-if="hasStocks(acc) && patternLine">{{ patternLine }}</template>回測數字是 2015 年到現在、扣過成本的結果，{{ backtestSource }}模擬帳戶跑一兩個月後可以拿來對照。</p>

    </details>
    <details class="card how">
      <summary>模擬怎麼算、數字從哪來</summary>
      <p class="muted">{{ paperSource }}</p>
      <p v-for="x in paperDecisions" :key="x.key" class="muted"><strong>{{ x.title }}</strong>（{{ x.label }}）：{{ x.text }}</p>
      <ul>
        <li>每個交易日 18:30 更新資料後，照收盤價決定要買賣什麼；下一個交易日用開盤價成交，買貴、賣便宜各 0.1% 當作滑價（實際成交價和想要的價格差一點點）。</li>
        <li>手續費 0.1425% 不打折、最低 20 元；賣出時證交稅 ETF 0.1%、個股 0.3%。可以買零股（不到 1,000 股的部分）：零股每邊另外多算 0.2%，整張和零股當成兩張單、各自最低 20 元。這是修正版的成本，換上之前的那段用的是舊的成本（看上面的帳本切換日）。</li>
        <li>開盤就漲停的不買、整天鎖跌停的賣不掉，留到下一天；開盤已經低於停損價的不買。</li>
        <li>個股收盤跌破停損價或出場均線，下一個交易日開盤賣。</li>
        <li>除權息當天把股利算進現金（實際要一個月左右才入帳，股利的稅和健保補充保費沒扣）；分割時調整股數。舊程式這一步沒做到（少算股利），修好的版本換上那天會寫在上面的帳本切換日。</li>
        <li>這裡不會送出任何真的單。之後要接真的券商，下單的開關由你自己打開。</li>
      </ul>
    </details>
    <Terms :keys="['模擬帳戶', '模擬實驗', '回測', '年化', '最大跌幅', '滑價', '零股', '基準']" />
    <details class="card fold">
      <summary>模擬實驗跑得怎樣（前瞻檢查）</summary>
      <ForwardView />
    </details>
  </div>
</template>

<script setup>
import { NButton, NDatePicker, NInputNumber, useDialog } from "naive-ui";
import { ymdLocal } from "../dates.js";
import { todayTaipei } from "../when.js";
import { fmtMoney, parseMoney } from "../holdings.js";
import { ask } from "../ask.js";
const dialog = useDialog();
import { computed, onMounted, ref } from "vue";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import LineChart from "../components/LineChart.vue";
import { api, getToday, money, pct, price, sign } from "../api.js";
import { getFreshness } from "../freshness.js";
import { twDay } from "../when.js";
import { backtestTag, decisionItem, restartConfirm } from "../site.js";
import { deadlineText } from "../forward.js";
import Terms from "../components/Terms.vue";
import ForwardView from "./ForwardView.vue";
import plansJson from "../plans.json";

const d = ref(null);
const loading = ref(true);
const error = ref("");
const main = ref("half");
const saving = ref(false);
const saveMsg = ref("");
const saveErr = ref(false);
const allDays = ref(false);
const allSkipped = ref(false);
const fresh = ref(null);
const patterns = ref([]);
const SIDE = { buy: "買", sell: "賣", dividend: "股利", split: "分割" };

const plansBt = plansJson.plans || {};
const choices = computed(() => (d.value?.accounts || []).filter((a) => !a.benchmark));
const acc = computed(() => d.value?.accounts.find((a) => a.id === main.value));
const bench = computed(() => d.value?.accounts.find((a) => a.benchmark));
const det = computed(() => d.value?.detail?.[main.value]);
const started = computed(() => (d.value?.accounts || []).map((a) => a.started_on).filter(Boolean).sort()[0] || null);
const statusRows = computed(() => {
  const b = bench.value?.return;
  // 每個帳戶都列（持股剛好一樣的也列，數字可能相同），最後一列是一直拿 0050 的基準
  const accs = [...choices.value, ...(bench.value ? [bench.value] : [])];
  return accs.map((a) => ({ ...a, pnl: a.equity != null && a.capital ? a.equity - a.capital : null,
    vs: a.benchmark || a.return == null || b == null ? null : a.return - b }));
});
const diff = computed(() => (acc.value?.return != null && bench.value?.return != null ? acc.value.return - bench.value.return : null));
const nextDay = computed(() => (det.value?.date ? twDay(det.value.date, d.value.calendar?.tw_holidays || []) : ""));
const series = computed(() => {
  const a = acc.value?.curve || [];
  if (a.length < 2) return [];
  const b = bench.value?.curve || [];
  return [
    { name: "0050", color: "--off", data: b.map((x) => ({ time: x.date, value: x.equity })) },
    { name: acc.value.name, color: "--on", data: a.map((x) => ({ time: x.date, value: x.equity })) },
  ];
});
const tradeDays = computed(() => {
  const out = [];
  for (const t of det.value?.trades || []) {
    if (!out.length || out.at(-1).date !== t.date) out.push({ date: t.date, trades: [] });
    out.at(-1).trades.push(t);
  }
  return out;
});
const shownDays = computed(() => (allDays.value ? tradeDays.value : tradeDays.value.slice(0, 10)));
const shownSkipped = computed(() => (allSkipped.value ? det.value?.skipped || [] : (det.value?.skipped || []).slice(0, 10)));
const nameOf = (id) => d.value?.accounts.find((a) => a.id === id)?.name || id;
// 持股相同的帳戶（same_as 指到代表帳戶）併到代表那一列
const groups = computed(() => {
  const accs = d.value?.accounts || [];
  const known = new Set(accs.map((a) => a.id));
  return accs.filter((a) => !a.same_as || !known.has(a.same_as))
    .map((rep) => ({ rep, twins: accs.filter((a) => a.same_as === rep.id && a.id !== rep.id) }));
});
// 帳戶停在比「應該要有的那天」舊
// 有資料暫停公告時不再說「最新應該是…」（最上面那條已經講了，試用回報：說法打架）
const behind = computed(() => !fresh.value?.notice?.text && !!(fresh.value?.expected && d.value?.data_date && d.value.data_date < fresh.value.expected));
// 個股只買還在算的型態（規則或模擬實驗；移除的後端已經拿掉）
const hasStocks = (a) => !!a && /個股/.test(`${a.name}${a.description || ""}`);
const patternLine = computed(() => {
  const ps = patterns.value.filter((p) => p.status === "live" || p.status === "paper");
  if (!patterns.value.length) return "";
  if (!ps.length) return "目前沒有在算的個股型態，個股那份先放現金。";
  return `個股只買這些型態：${ps.map((p) => `${p.name}（${p.status === "paper" ? "模擬實驗" : "規則"}）`).join("、")}。`;
});
// 拿掉的配法（例如七成跟規則、三成 0050）留成這個帳戶旁邊的對照線，顯示回測數字；名字照 API（sitenames.DISPLAY_NAMES）
const refLines = (a) => (a?.reference_plans || []).filter((k) => plansBt[k])
  .map((k) => ({ ...plansBt[k], name: a.reference_names?.[k] || plansBt[k].name }));
// 數字的來源（後端 siteinfo.number_sources）
const paperSource = computed(() => d.value?.sources?.paper?.text || "模擬實驗的正式成績看前瞻檢查（1 月起才有），這裡的帳戶只用來對帳。");
const backtestSource = computed(() => d.value?.sources?.backtest?.text || "回測數字是用修正前的算法算的，1 月重新驗證後更新。");
// 回測數字旁邊的短標：照 API 的 sources（1 月重跑成修正後的算法就自動改），不寫死
const btTag = computed(() => backtestTag(d.value?.sources));
// 代定事項放在對應的位置：b3（股息修正版）、b5（不讀網站資料庫）都和模擬帳戶的數字有關
const paperDecisions = computed(() => ["b3", "b5"].map((k) => decisionItem(d.value?.decisions, k)).filter(Boolean));

const wan = (x, digits = 0) => (x == null ? "—" : (x / 1e4).toLocaleString("zh-TW", { maximumFractionDigits: digits, minimumFractionDigits: digits }));
const md = (s) => (s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : "—");
const pct0 = (x) => (x == null ? "—" : `${Math.round(x * 100)}%`);
const signed = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${money(x)}`);
function orderAmount(o) {
  if (o.side === "sell") return o.shares ? `全部 ${money(o.shares)} 股` : "全部";
  return o.value ? `約 ${money(o.value)} 元` : "";
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    d.value = await api.get("/paper");
    main.value = d.value.config.main;
    capNum.value = d.value.config.capital;
    startOn.value = d.value.config.start_on || null;
  } catch (e) {
    error.value = e.message;
  } finally {
    loading.value = false;
  }
}

async function choose(id) {
  if (id === main.value) return;
  main.value = id;
  try { await api.put("/paper", { main: id }); } catch { /* 只是記住先看哪個，存不了下次再選就好 */ }
}

const setupOpen = ref(false);
const foldOpen = ref(false);
const startOn = ref(null);
const capNum = ref(null);
const badStart = (ts) => { const x = ymdLocal(ts); return x > todayTaipei() || x < (d.value?.config?.earliest_start || "2025-10-01"); };
async function restart() {
  const cap = Number(capNum.value);
  if (!(cap > 0)) { saveErr.value = true; saveMsg.value = "請填本金，例如 1,000,000"; return; }
  const started = (d.value?.accounts || []).map((a) => a.started_on).filter(Boolean).sort()[0];
  if (!(await ask(dialog, restartConfirm(money(cap), started), { yes: "重新開始", danger: true }))) return;
  saving.value = true;
  try {
    await api.put("/paper", { capital: cap, start_on: startOn.value || null });
    saveErr.value = false;
    setupOpen.value = false;
    saveMsg.value = "";
    await load();
  } catch (e) {
    saveErr.value = true;
    saveMsg.value = e.message;
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  load();
  getFreshness().then((f) => (fresh.value = f)).catch(() => {});
  getToday().then((t) => (patterns.value = t.patterns || [])).catch(() => {});
});
</script>

<style scoped>
.head h1 { font-size: var(--fs-h1); margin: 4px 4px 2px; }
.head p { margin: 0 4px 12px; }
.status { display: grid; gap: 8px; }
.fold > summary { cursor: pointer; font-weight: 600; font-size: var(--fs-body); }
.fold[open] > summary { margin-bottom: 12px; }
.status p { margin: 0; line-height: 1.5; }
.setbtn { justify-self: start; }
.setbtn.top { justify-self: end; margin-bottom: -4px; }
.setup { border-top: 0 !important; padding-top: 0 !important; border-bottom: 1px solid var(--line); padding-bottom: 12px; }
.setup { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; border-top: 1px solid var(--line); padding-top: 12px; }
.setup label { display: grid; gap: 4px; font-size: var(--fs-small); color: var(--muted); }
.setup .setbtns { display: flex; gap: 8px; align-items: end; }
.setup p { grid-column: 1 / -1; }
.stbl td:first-child { white-space: normal; }
.stbl tr { cursor: pointer; }
.stbl tr.sel td { font-weight: 600; }
.plans { display: flex; gap: 6px; overflow-x: auto; margin: 0 -2px 12px; padding: 2px; }
.plans button { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 8px 12px; min-width: 120px; text-align: left; }
.plans button.on { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
.plans .pn { font-size: var(--fs-small); white-space: nowrap; }
.plans .num { font-size: var(--fs-small); }
.tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 4px; }
.tile { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 12px; min-width: 0; }
.tile .k { color: var(--muted); font-size: var(--fs-small); }
.tile .v { font-size: var(--fs-h1); font-weight: 700; margin: 2px 0; }
.tile .d { color: var(--muted); font-size: var(--fs-micro); }
@media (max-width: 480px) {
  .tiles { grid-template-columns: 1fr 1fr; }
  .tiles .tile:first-child { grid-column: 1 / -1; }
}
.row { padding: 10px 0; border-bottom: 1px solid var(--line); }
.row:first-child { padding-top: 0; }
.row:last-child { border-bottom: 0; padding-bottom: 0; }
.line { display: flex; align-items: center; gap: 8px; }
.sid { font-weight: 600; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sid.plain { color: var(--text); }
.amt { font-weight: 600; }
.meta { display: flex; justify-content: space-between; gap: 8px; font-size: var(--fs-small); margin-top: 4px; }
.why { color: var(--muted); font-size: var(--fs-small); margin-top: 4px; line-height: 1.45; }
.sl { white-space: nowrap; }
.none { margin: 0; }
.day { font-size: var(--fs-small); color: var(--muted); font-weight: 600; margin: 14px 0 2px; }
.day.first { margin-top: 0; }
.chip.dividend, .chip.split { color: var(--on); }
.list { padding: 4px 16px; }
.prow { display: flex; width: 100%; justify-content: space-between; align-items: center; gap: 8px; border: 0; border-bottom: 1px solid var(--line);
  border-radius: 0; background: none; padding: 12px 0; text-align: left; }
.prow:last-child { border-bottom: 0; }
.prow.sel .pname { font-weight: 700; }
.prow:disabled { cursor: default; color: var(--text); }
.pname { display: flex; flex-direction: column; gap: 2px; }
.bt { display: block; font-size: var(--fs-small); }
.note { margin: 6px 4px 0; font-size: var(--fs-small); }
.small { font-size: var(--fs-small); }
.cap { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.cap label { width: 100%; color: var(--muted); font-size: var(--fs-small); }
.cap input { flex: 1; min-width: 140px; }
.how summary { cursor: pointer; font-weight: 600; }
.how ul { margin: 10px 0 0; padding-left: 20px; color: var(--muted); font-size: var(--fs-small); line-height: 1.6; }
.twin { font-size: var(--fs-micro); color: var(--muted); white-space: nowrap; }
.twin-note { font-size: var(--fs-small); }
.grp { border-bottom: 1px solid var(--line); }
.grp:last-child { border-bottom: 0; }
.grp .prow { border-bottom: 0; }
.twins { display: flex; flex-wrap: wrap; gap: 4px 10px; align-items: baseline; font-size: var(--fs-small); padding: 0 0 10px; }
.twins .link.on { font-weight: 700; }
.day-s { font-size: var(--fs-small); color: var(--muted); font-variant-numeric: tabular-nums; min-width: 3em; }
.more { display: block; width: 100%; margin-top: 10px; padding: 10px; border: 0; border-top: 1px solid var(--line); background: none; color: var(--accent); font: inherit; cursor: pointer; }
</style>
