<template>
  <MeTabs />
  <UsPaper v-if="market.us" />
  <Loading v-else-if="loading" />
  <div v-else-if="error" class="card error">讀不到模擬帳戶：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="paper">
    <header class="head">
      <h1>模擬帳戶</h1>
    </header>

    <!-- 狀態卡：第幾輪、哪天開始、每個帳戶現在賺賠多少（使用者 12/22：看不出有沒有開始、也沒有損益） -->
    <div class="card status">
      <!-- 設定放在最上面（使用者 12/22）：從哪天開始、多少本金 -->
      <form v-if="setupOpen" class="setup" @submit.prevent="restart">
        <label>從哪天開始
          <NDatePicker v-model:formatted-value="startOn" value-format="yyyy-MM-dd" type="date" clearable :input-readonly="true"
            :is-date-disabled="badStart" placeholder="空白＝下一個交易日" /></label>
        <label v-bind="capEnter">本金
          <NInputNumber v-model:value="capNum" :show-button="false" :min="100000" :max="100000000" :format="fmtMoney" :parse="parseMoney"
            :input-props="{ inputmode: 'numeric', 'aria-label': '本金' }"
            @blur="(e) => (capBad = Number.isNaN(parseMoney(e.target.value)))"><template #prefix>NT$</template></NInputNumber>
          <span v-if="capBad" class="error">格式不對，沒有改</span></label>
        <div class="setbtns">
          <NButton type="primary" attr-type="submit" :loading="saving">用這個設定重新開始</NButton>
          <NButton @click="setupOpen = false">取消</NButton>
        </div>
        <p class="warn small">重新開始後，現在的紀錄就看不到了</p>
        <p v-if="saveMsg" class="small" :class="{ error: saveErr }">{{ saveMsg }}</p>
      </form>
      <!-- 不寫第幾輪（使用者 12/22：看不懂第 3 輪是什麼），只寫從哪天開始、本金多少 -->
      <template v-if="!started">
        <div class="top">
          <strong>{{ d.config.start_on ? `從 ${shortDay(d.config.start_on)} 開始` : "下一個交易日開始" }}・本金 {{ wan(d.config.capital) }} 萬</strong>
          <NButton v-if="!setupOpen" size="small" secondary aria-label="改開始日期或本金" @click="setupOpen = true"><Icon name="settings" />&nbsp;改<span class="long">開始日期或本金</span><span class="short">設定</span></NButton>
        </div>
        <table class="stbl"><tbody><tr v-for="a in statusRows" :key="a.id"><td>{{ a.name }}</td><td class="muted">還沒開始</td></tr></tbody></table>
      </template>
      <template v-else>
        <div class="top">
          <strong>{{ shortDay(started) }} 開始・本金 {{ wan(d.config.capital) }} 萬</strong>
          <NButton v-if="!setupOpen" size="small" secondary aria-label="改開始日期或本金" @click="setupOpen = true"><Icon name="settings" />&nbsp;改<span class="long">開始日期或本金</span><span class="short">設定</span></NButton>
        </div>
        <table class="stbl">
          <thead><tr><th>帳戶</th><th>賺賠</th><th>報酬</th><th>比 0050</th><th>從高點<br />最多跌</th></tr></thead>
          <tbody>
            <tr v-for="a in statusRows" :key="a.id" @click="!a.benchmark && show(a.id)">
              <td><button v-if="!a.benchmark" type="button" class="acct"><i v-for="(x, k) in nameParts(a.name)" :key="k" :class="{ hang: x.endsWith('、') }">{{ x }}<span v-if="k === nameParts(a.name).length - 1" aria-hidden="true">&nbsp;›</span></i></button><template v-else>{{ a.name }}</template><span v-if="a.started_on && a.started_on !== started" class="muted late">・{{ shortDay(a.started_on) }} {{ a.started_on > started ? "才" : "就" }}開始</span></td>
              <td class="num" :class="sign(a.pnl)">{{ signed(a.pnl) }}</td>
              <td class="num" :class="sign(a.return, 2)">{{ pct(a.return, 2) }}</td>
              <td class="num" :class="sign(a.vs, 2)">{{ a.benchmark ? "—" : a.vs == null ? "—" : `${a.vs > 0 ? "+" : ""}${(a.vs * 100).toFixed(2).replace("-", "−")}%` }}</td>
              <td class="num">{{ a.drop == null ? "—" : a.drop > -0.0005 ? "沒跌過" : pct(a.drop, 1) }}</td>
            </tr>
          </tbody>
        </table>
      </template>
      <p v-if="d.data_date" class="small" :class="behind ? 'warn' : 'muted'">{{ md(d.data_date) }} 收盤<template v-if="behind">，{{ md(fresh.expected) }} 的還沒更新</template></p>
      <!-- 隔日沖三版每天的結果自己一頁（使用者 12/31），這裡只留去那一頁的入口 -->
      <RouterLink to="/overnight" class="small more-link">看隔日沖 ›</RouterLink>
    </div>

    <div v-if="d.error" class="banner">{{ d.error.date }} 的模擬帳戶沒更新成功，數字停在上一次。</div>

    <!-- 他看的就是上面那張表（使用者 12/28）；點一列才從下面滑上來那個帳戶的持股、排好的單和成交 -->
    <Sheet v-if="foldOpen && acc?.started_on" :title="`${nameOfPicked}（模擬）`" :side="wide ? 'right' : 'bottom'" @close="foldOpen = false">
    <div class="paper">
    <nav v-if="full.on && started" class="plans" aria-label="配法">
      <button v-for="a in choices" :key="a.id" :class="{ on: a.id === main }" :aria-pressed="a.id === main" @click="choose(a.id)">
        <span class="pn">{{ a.name }}</span>
        <span v-if="a.return != null" class="num" :class="sign(a.return)">{{ pct(a.return) }}</span>
        <span v-if="a.same_as" class="twin">持股同「{{ nameOf(a.same_as) }}」</span>
      </button>
    </nav>

    <!-- 還沒開始時上面的狀態卡已經說了 -->
    <template v-if="acc?.started_on">
      <div v-if="full.on" class="tiles">
        <div class="tile">
          <div class="k">現在淨值</div>
          <div class="v num">{{ wan(acc.equity, 1) }} 萬</div>
          <div class="d"><span :class="sign(acc.return, 2)">{{ pct(acc.return, 2) }}</span>・{{ shortDay(acc.started_on) }} 開始，本金 {{ wan(acc.capital) }} 萬</div>
        </div>
        <div class="tile">
          <div class="k">一直抱 0050</div>
          <div class="v num" :class="sign(benchRet, 2)">{{ pct(benchRet, 2) }}</div>
          <div class="d">{{ benchRet == null ? "沒有同一天的數字可以比" : acc.started_on === bench?.started_on ? "同一天、同樣本金開始" : `也從 ${shortDay(acc.started_on)} 算起` }}</div>
        </div>
        <div class="tile">
          <div class="k">比 0050</div>
          <div class="v num" :class="sign(diff, 2)">{{ diff == null ? "—" : `${diff > 0 ? "+" : ""}${(diff * 100).toFixed(2).replace("-", "−")}%` }}</div>
          <div class="d">{{ diff == null ? "" : diff > 0.0005 ? "目前贏" : diff < -0.0005 ? "目前輸" : "差不多" }}・資料到 {{ md(det?.date) }}</div>
        </div>
      </div>

      <h2>{{ nextDay ? `${nextDay} 開盤` : "下個交易日開盤" }}模擬買賣</h2>
      <div class="card">
        <p v-if="!det.orders.length" class="muted none">不用動，繼續抱著。</p>
        <div v-for="(o, k) in det.orders" :key="k" class="row">
          <div class="line">
            <span class="chip" :class="o.side">{{ o.side === "buy" ? "買" : "賣" }}</span>
            <RouterLink :to="`/stock/${o.stock_id}`" class="sid">{{ o.stock_id }} {{ o.name }}</RouterLink>
            <span class="amt num">{{ orderAmount(o) }}</span>
          </div>
          <div class="why">{{ plainReason(o.reason) }}<span class="sl">・{{ plainReason(o.sleeve) }}</span></div>
        </div>
      </div>

      <template v-if="series.length">
        <h2>淨值走勢</h2>
        <div class="card">
          <div class="muted small">藍線 {{ endText(1) }}：{{ acc.name }}<template v-if="series.length > 1">　<span class="key">灰線 {{ endText(0) }}：一直抱 0050<template v-if="acc.started_on !== bench?.started_on">（也從 {{ shortDay(acc.started_on) }} 算起）</template></span></template></div>
          <LineBars :dates="chart.dates" :series="chart.series" :height="200" :yfmt="(v) => `${(v / 1e4).toLocaleString('zh-TW', { maximumFractionDigits: 2 })} 萬`" :tfmt="money" />
        </div>
      </template>

      <h2>持股 <span class="count">{{ md(det.date) }} 收盤</span></h2>
      <div class="card">
        <div v-for="p in det.positions" :key="p.stock_id" class="row">
          <div class="line">
            <RouterLink :to="`/stock/${p.stock_id}`" class="sid">{{ p.stock_id }} {{ p.name }}</RouterLink>
            <span class="amt num">{{ money(p.value) }}</span>
          </div>
          <div class="meta">
            <span>{{ money(p.shares) }} 股・均價 {{ price(p.cost) }}・收盤 {{ price(p.close) }}</span>
            <span class="num" :class="sign(p.pnl_pct)">{{ signed(p.pnl) }}（{{ pct(p.pnl_pct) }}）</span>
          </div>
          <div class="meta muted">
            <span>{{ plainReason(p.sleeves.join("、")) }}・占 {{ pct0(p.weight) }}<template v-if="p.stop">・停損 {{ price(p.stop) }}</template></span>
            <span>{{ shortDay(p.entry_date) }} 買</span>
          </div>
        </div>
        <div class="row">
          <div class="line"><span class="sid plain">現金</span><span class="amt num">{{ money(det.cash) }}</span></div>
          <div class="meta muted"><span>占 {{ pct0(det.cash / det.equity) }}</span></div>
        </div>
      </div>

      <h2>成交紀錄 <span class="count">{{ det.trade_count }} 筆・手續費和稅 {{ money(det.fees_total) }} 元<template v-if="det.dividends_total">・配息 {{ money(det.dividends_total) }} 元</template></span></h2>
      <div class="card">
        <p v-if="!det.trades.length" class="muted none">還沒有成交</p>
        <template v-for="(g, k) in shownDays" :key="g.date">
          <div class="day" :class="{ first: k === 0 }">{{ shortDay(g.date) }}</div>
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
            <div class="why">{{ plainReason(t.reason) }}<span v-if="t.sleeve" class="sl">・{{ plainReason(t.sleeve) }}</span></div>
          </div>
        </template>
        <NButton v-if="tradeDays.length > shownDays.length" block secondary class="more" @click="allDays = true">看更早的 {{ tradeDays.length - shownDays.length }} 天</NButton>
      </div>

      <template v-if="full.on && (det.skipped || []).length">
        <h2>沒成交 <span class="count">{{ det.skipped.length }} 筆</span></h2>
        <div class="card">
          <div v-for="(x, k) in shownSkipped" :key="k" class="row">
            <div class="line">
              <span class="day-s">{{ shortDay(x.date) }}</span>
              <RouterLink :to="`/stock/${x.stock_id}`" class="sid">{{ x.stock_id }} {{ x.name }}</RouterLink>
            </div>
            <div class="why">{{ plainReason(x.reason) }}<span v-if="x.sleeve" class="sl">・{{ plainReason(x.sleeve) }}</span></div>
          </div>
          <NButton v-if="det.skipped.length > shownSkipped.length" block secondary class="more" @click="allSkipped = true">看全部 {{ det.skipped.length }} 筆</NButton>
        </div>
      </template>
    </template>
    </div>
    </Sheet>

    <!-- 以下是 Claude 看的（full.js） -->
    <details v-if="full.on" class="card how">
      <summary>模擬怎麼算、數字從哪來</summary>
      <p class="muted">{{ paperSource }}</p>
      <p v-if="ledgerNote" class="muted">{{ ledgerNote }}</p>
      <ul>
        <li>每個交易日 18:30 更新資料後，照收盤價決定要買賣什麼；下一個交易日用開盤價成交，買貴、賣便宜各 0.1% 當作滑價（實際成交價和想要的價格差一點點）。</li>
        <li>手續費 0.1425% 不打折、最低 20 元；賣出時證交稅 ETF 0.1%、個股 0.3%。可以買零股（不到 1,000 股的部分）：零股每邊另外多算 0.2%，整張和零股當成兩張單、各自最低 20 元。</li>
        <li>開盤就漲停的不買、整天鎖跌停的賣不掉，留到下一天；開盤已經低於停損價的不買。</li>
        <li>個股收盤跌破停損價或出場均線，下一個交易日開盤賣。</li>
        <li>除權息當天把股利算進現金（實際要一個月左右才入帳，股利的稅和健保補充保費沒扣）；分割時調整股數。</li>
        <li>這裡不會送出任何真的單。</li>
      </ul>
    </details>
    <Terms :keys="['模擬帳戶', '滑價', '零股', '基準']" v-if="full.on" />
  </div>
</template>

<script setup>
import Icon from "../components/Icon.vue";
import { NButton, NDatePicker, NInputNumber, useDialog } from "naive-ui";
import { shortDay, ymdLocal } from "../dates.js";
import { todayTaipei } from "../when.js";
import { fmtMoney, parseMoney } from "../holdings.js";
import { ask } from "../ask.js";
const dialog = useDialog();
import { computed, onMounted, ref, watch } from "vue";
import UsPaper from "../components/UsPaper.vue";
import { market } from "../market.js";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import LineBars from "../components/market/LineBars.vue";
import { api, money, pct, price, sign } from "../api.js";
import { getFreshness } from "../freshness.js";
import { twDay } from "../when.js";
import { restartConfirm } from "../site.js";
import { accountRows, benchCurve, benchReturn, ledgerNoteOf, nameParts, plainReason, startPrefill, toLines } from "../paper.js";
import { selectOnEnter, trackEditing } from "../fields.js";
import Terms from "../components/Terms.vue";
import "../components/holdings/holdings.css";
import Sheet from "../components/holdings/Sheet.vue";
import { full } from "../full.js";
import { useWide } from "../media.js";

const wide = useWide();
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
const SIDE = { buy: "買", sell: "賣", dividend: "配息", split: "分割" };

const foldOpen = ref(false);
function show(id) { choose(id); foldOpen.value = true; }
const choices = computed(() => (d.value?.accounts || []).filter((a) => !a.benchmark));
const acc = computed(() => d.value?.accounts.find((a) => a.id === main.value));
const bench = computed(() => d.value?.accounts.find((a) => a.benchmark));
const det = computed(() => d.value?.detail?.[main.value]);
const started = computed(() => (d.value?.accounts || []).map((a) => a.started_on).filter(Boolean).sort()[0] || null);
const statusRows = computed(() => accountRows(d.value?.accounts));
// 0050 從這個帳戶開始那天算起的報酬（晚開始的帳戶不能拿 0050 更早的起點比）
const benchRet = computed(() => benchReturn(acc.value, bench.value));
const diff = computed(() => (acc.value?.return != null && benchRet.value != null ? acc.value.return - benchRet.value : null));
const nextDay = computed(() => (det.value?.date ? twDay(det.value.date, d.value.calendar?.tw_holidays || []) : ""));
const series = computed(() => {
  const a = acc.value?.curve || [];
  if (a.length < 2) return [];
  const b = benchCurve(acc.value, bench.value);
  return [
    ...(b.length ? [{ name: "0050", color: "--off", data: b.map((x) => ({ time: x.date, value: x.equity })) }] : []),
    { name: "這個帳戶", color: "--on", data: a.map((x) => ({ time: x.date, value: x.equity })) },
  ];
});
const chart = computed(() => toLines(series.value));
const endText = (k) => `${wan(series.value.at(k - 2)?.data.at(-1)?.value, 1)} 萬`; // 線的最右邊是多少錢：1＝這個帳戶，0＝0050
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
const nameOfPicked = computed(() => (acc.value?.name || "").replace(/（.*）$/, ""));
const nameOf = (id) => d.value?.accounts.find((a) => a.id === id)?.name || id;
// 帳戶停在比「應該要有的那天」舊
// 有資料暫停公告時不再說「最新應該是…」（最上面那條已經講了，試用回報：說法打架）
const behind = computed(() => !fresh.value?.notice?.text && !!(fresh.value?.expected && d.value?.data_date && d.value.data_date < fresh.value.expected));
// 數字的來源（後端 siteinfo.number_sources）
const paperSource = computed(() => d.value?.sources?.paper?.text || "模擬實驗的正式成績看前瞻檢查（自動檢查還沒接上，還沒有成績），這裡的帳戶只用來對帳。");
const ledgerNote = computed(() => ledgerNoteOf(acc.value));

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
    startOn.value = startPrefill(d.value.config);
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
// 設定填到一半時 App 不自動重畫
trackEditing(setupOpen);
watch(setupOpen, () => { capBad.value = false; });
const startOn = ref(null);
const capNum = ref(null);
const capBad = ref(false); // 離開欄位時看不懂：數字放回原本的，要說一聲
const capEnter = selectOnEnter(false);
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
});
</script>

<style scoped>
.head h1 { font-size: var(--fs-h1); margin: 4px 4px 2px; }
.paper > .head.head { margin-bottom: 12px; }
.head p { margin: 0 4px 12px; }
.status { max-width: 792px; display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
.top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.status p { margin: 0; line-height: 1.5; }
.setup { border-top: 0 !important; padding-top: 0 !important; border-bottom: 1px solid var(--line); padding-bottom: 12px; }
.setup { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; border-top: 1px solid var(--line); padding-top: 12px; }
.setup label { display: grid; gap: 4px; font-size: var(--fs-small); color: var(--muted); }
.setup .setbtns { display: flex; gap: 0; align-items: end; flex-wrap: wrap; }
.setup .setbtns > * + * { margin-left: 10px; }
.setup { max-width: 760px; }
.setup p { grid-column: 1 / -1; }
.stbl td:first-child { white-space: normal; }
.stbl thead + tbody tr { cursor: pointer; }
.stbl th { vertical-align: bottom; line-height: 1.3; }
.stbl td { height: 44px; }
/* 電腦版不拉滿：名稱和數字離太遠會看錯列 */
.top, .stbl { max-width: 760px; }
.short { display: none; }
.key { display: inline-block; }
/* 手機：不列金額（本金都一樣，看報酬就好），位置讓給名稱；欄距小一點、「才開始」可以換行 */
@media (max-width: 599px) { .stbl th, .stbl td { padding-left: 2px; padding-right: 2px; } .stbl .late { white-space: normal; } .stbl thead th:nth-child(2), .stbl thead + tbody td:nth-child(2) { display: none; } .stbl tr > :last-child { padding-left: 8px; }
  .long { display: none; } .short { display: inline; } } /* 有年份之後，長的按鈕會把標題擠成兩行 */
@media (max-width: 374px) { .stbl { font-size: var(--fs-micro); } }
.late { font-size: var(--fs-micro); }
/* 名稱本身是按鈕：看得出來可以點，鍵盤也按得到 */
.acct { border: 0; background: none; padding: 0; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.acct i { display: inline-block; font-style: normal; }
.acct .hang { margin-right: -0.5em; } /* 「、」右半邊是空的，不讓它把字擠到下一行 */
.acct span { color: var(--muted); }
.more-link { justify-self: start; line-height: 44px; margin: -6px 0 -12px; }
.plans { display: flex; gap: 6px; overflow-x: auto; margin: 0 -2px 12px; padding: 2px; }
.plans button { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 8px 12px; flex: none; min-width: 120px; max-width: 190px; text-align: left; }
.plans button.on { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
.plans .pn { font-size: var(--fs-small); }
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
.small { font-size: var(--fs-small); }
.how summary { cursor: pointer; font-weight: 600; }
.how ul { margin: 10px 0 0; padding-left: 20px; color: var(--muted); font-size: var(--fs-small); line-height: 1.6; }
.twin { font-size: var(--fs-micro); color: var(--muted); }
.day-s { font-size: var(--fs-small); color: var(--muted); font-variant-numeric: tabular-nums; min-width: 3em; }
.more { display: block; width: 100%; margin-top: 10px; padding: 10px; border: 0; border-top: 1px solid var(--line); background: none; color: var(--accent); font: inherit; cursor: pointer; }
/* 面板（holdings.css）也有 .line、h2，這裡蓋回來 */
.paper h2 { margin: 22px 0 8px; }
.paper h2:first-child { margin-top: 4px; }
.paper .line { min-height: 0; border-top: 0; padding-top: 0; }
</style>
