<!-- 資產（使用者 12/26）：台股、美股、各家銀行的現金、信貸放在一起，算淨資產和實際曝險，再和照策略訂的風險線、規則的狀態比。
     只講事實，不說該買賣什麼；金額自己填，不連銀行。 -->
<template>
  <MeTabs />
  <h1 class="hide">資產</h1>
  <Loading v-if="loading && !data" />
  <div v-else-if="error" class="card error" role="alert">{{ error }}　<NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk wealth">
    <!-- 一打開先看到結果：風險線、規則、金額是不是舊的。沒事也寫一行，不然分不出是沒事還是沒比 -->
    <section class="card now" aria-label="現在的狀態">
      <template v-for="x in alerts" :key="x.key"><p class="warn"><b>{{ x.text }}</b></p>
        <div v-if="x.key === 'cash-ask'" class="acts"><NButton :loading="asking" @click="settled">現金改好了</NButton><NButton v-if="count" quaternary @click="openAll">一次更新金額</NButton><span v-if="askErr" class="error" role="alert">{{ askErr }}</span></div></template>
      <p v-if="!lineAlert"><span>{{ linesText(checks) }}</span></p>
      <p v-if="rule.state !== 'off'"><span>{{ rule.text }}</span></p>
      <p v-if="stale" class="warn"><span>{{ stale }}</span></p>
      <div v-if="stale && !data.unsettled" class="acts"><NButton @click="openAll">一次更新金額</NButton></div>
    </section>

    <section class="card" aria-label="淨資產">
      <p class="muted">淨資產{{ partial ? `（還沒填${partial}）` : "" }}</p>
      <p class="money-big">{{ minus(w.net) }}<span class="cur">NT$</span>{{ money(Math.abs(w.net)) }}</p>
      <p class="muted num">資產 {{ moneyIn(w.assets) }}{{ w.debt ? `，扣掉信貸 ${moneyIn(w.debt)}` : "" }}</p>
      <template v-if="alloc.length">
        <div class="stack" aria-hidden="true"><i v-for="p in alloc" :key="p.key" :class="p.key" :style="{ width: `${p.width}%` }" /></div>
        <ul class="alloc"><li v-for="p in alloc" :key="p.key"><i :class="p.key" aria-hidden="true" /><span>{{ p.name }}</span><span class="num">{{ moneyIn(p.value) }}</span><b class="num">{{ p.pct }}%</b></li></ul>
      </template>
      <p v-if="missing" class="warn small">{{ missing }}。</p>
      <p class="muted small">{{ [closes && `股票用 ${closes} 收盤`, usesFx && `1 美元換 ${w.rate.toFixed(2)} 台幣（${shortDay(w.fxDate)}）`].filter(Boolean).join("；") }}</p>
    </section>

    <NetHistory v-if="log" :days="log" :today="today" :why="why" :err="logErr" @drop="drop" />

    <div class="grid2">
      <section class="card">
        <div class="rowhead"><h3>各家銀行的現金</h3><b v-if="data.cash?.length" class="num">{{ moneyIn(w.cash) }}</b></div>
        <p v-if="!data.cash" class="muted">還沒填。活存、定存、外幣都算，一家一筆。</p>
        <p v-else-if="!data.cash.length" class="muted">你說沒有現金。</p>
        <button v-for="(c, i) in data.cash || []" :key="i" type="button" class="line" :aria-label="`改 ${c.bank}`" @click="open('cash', i)">
          <span>{{ c.bank }}<i :class="isOld(c, today) ? 'warn' : 'muted'">{{ shortDay(c.on) }} 填的</i></span>
          <span class="num r">{{ moneyIn(c.amount, c.ccy === "USD" ? "US$" : "NT$") }}<i v-if="c.ccy === 'USD' && w.rate" class="muted">約 {{ moneyIn(c.amount * w.rate) }}</i></span><span class="chev" aria-hidden="true">改</span>
        </button>
        <div class="acts"><NButton @click="open('cash')">加一筆現金</NButton><NButton v-if="!data.cash" quaternary :disabled="busy" @click="none('cash')">沒有</NButton></div>
      </section>
      <section class="card">
        <div class="rowhead"><h3>信貸</h3><b v-if="data.loans?.length" class="num">{{ moneyIn(w.debt) }}</b></div>
        <p v-if="!data.loans" class="muted">還沒填。一筆信貸記一筆，填現在還剩的本金。</p>
        <p v-else-if="!data.loans.length" class="muted">沒有信貸。</p>
        <button v-for="(c, i) in data.loans || []" :key="i" type="button" class="line" :aria-label="`改 ${c.bank}`" @click="open('loans', i)">
          <span>{{ c.bank }}<i class="muted">{{ loanText(c) }}</i><i :class="isOld(c, today) ? 'warn' : 'muted'">{{ shortDay(c.on) }} 填的</i></span>
          <span class="num r">{{ moneyIn(c.left) }}</span><span class="chev" aria-hidden="true">改</span>
        </button>
        <p v-if="w.owes && (w.monthly || w.interest)" class="muted small num">{{ [w.monthly && `每月一共還 ${moneyIn(w.monthly)}`, w.interest && `一年利息大約 ${moneyIn(w.interest)}`].filter(Boolean).join("，") }}{{ w.noRate.length && w.interest ? `（${w.noRate.join("、")} 沒填利率，沒算）` : "" }}。</p>
        <div class="acts"><NButton @click="open('loans')">加一筆信貸</NButton><NButton v-if="!data.loans" quaternary :disabled="busy" @click="none('loans')">沒有</NButton></div>
      </section>
    </div>
    <p v-if="fillErr" class="error foot" role="alert">{{ fillErr }}</p>
    <div v-if="count && !stale && !data.unsettled" class="acts all"><NButton @click="openAll">一次更新金額</NButton></div>
    <p class="muted foot">自己填，不連銀行，也不用填帳號。金額只存在這個要登入的網站，沒有放進每天的備份。</p>

    <section class="card">
      <h3>風險線</h3>
      <p class="muted">照策略訂的，數字是暫定的，等你填好現金和信貸再重新評估。拿來對照，不是叫你買賣。在線內不代表安全，這裡也沒有停損線。</p>
      <div v-for="l in checks" :key="l.key" class="setline">
        <div class="rowhead"><span>{{ l.name }}</span><b class="num">{{ l.limit == null ? (l.state === "wait" ? "—" : "不訂") : `${Number(l.limit.toFixed(1))}${l.key === "months_min" ? " 個月" : "%"}` }}<span v-if="!l.mine && l.limit != null" class="muted small">（暫定）</span></b></div>
        <p v-if="l.limit != null || l.state === 'wait'"><span v-if="l.wait || l.state === 'na'" class="muted">{{ l.nowText }}</span><template v-else><span class="muted">現在</span> <b class="num" :class="{ warn: l.state === 'over' }">{{ l.nowText }}</b>
          <span :class="l.state === 'over' ? 'warn' : 'muted'">{{ l.state === "ok" ? "，在線內" : l.key === "exposure_max" ? "，超過" : "，不夠" }}</span></template></p>
        <p v-if="roomText(w, l)" class="small" :class="l.state === 'over' ? 'warn' : 'muted'">{{ roomText(w, l) }}</p>
        <p v-if="l.mine" class="muted small">這是你改的{{ plan[l.key] ? `，照策略是 ${plan[l.key]}${l.key === "months_min" ? " 個月" : "%"}` : "" }}。</p>
        <details><summary>{{ l.mine ? "照策略是怎麼訂的" : l.limit == null && l.state !== "wait" ? "為什麼不訂" : "為什麼是這個數字" }}</summary>
          <p v-for="t in planWhy(l.key, target, plan)" :key="t" class="muted small">{{ t }}</p>
          <p v-if="l.key === 'exposure_max' && l.limit" class="muted small">{{ lineMeans(l.limit) }}。</p>
          <p v-if="l.key !== 'exposure_max' && w.owes" class="muted small">借來的錢也算在現金裡。</p></details>
      </div>
      <div v-if="!edits" class="acts"><NButton @click="edits = true">自己改數字</NButton></div>
      <form v-else class="setlines" @submit.prevent="saveLines">
        <NumField v-for="l in checks" :key="l.key" v-model="form[l.key]" :label="l.name" :unit="UNIT[l.key]" :placeholder="plan[l.key] ? `空白就照策略：${plan[l.key]}` : '空白就不訂'" :max="MAX[l.key]" />
        <p v-if="lineErr" class="error" role="alert">{{ lineErr }}</p>
        <div class="acts"><NButton type="primary" attr-type="submit" :loading="busy" :disabled="!changed">存</NButton><NButton quaternary @click="noEdits">取消</NButton><span v-if="changed" class="warn small">改了還沒存</span></div>
      </form>
    </section>

    <div class="tiles">
      <div class="tile"><div class="k">實際曝險（跟淨資產比）</div><div class="v">{{ w.filled ? pctText(w.ratio, 0) : "—" }}</div>
        <div class="d">{{ !w.filled ? "先填現金和信貸才算得準。" : w.net > 0 ? "" : w.net < 0 ? "負債比資產多，算不出幾 %。" : "淨資產是 0，算不出幾 %。" }}等於有 {{ moneyIn(w.exposure) }} 跟著大盤漲跌{{ levered.length ? `（${levered.join("、")}）` : "" }}</div></div>
      <div class="tile"><div class="k">現金夠付幾個月信貸</div><div class="v">{{ !w.owes || !w.cashKnown ? "—" : w.cash >= w.debt ? "夠全部還清" : w.months == null ? "—" : `${N(w.months, 1)} 個月` }}</div>
        <div class="d">{{ !w.loansKnown ? "先填信貸" : !w.owes ? "沒有信貸" : !w.cashKnown ? "先填現金" : w.cash < w.debt && w.months == null && w.noMonthly.length ? `${w.noMonthly.join("、")} 沒填每月還多少` : "只算還信貸，沒算生活費" }}</div></div>
    </div>

    <section v-if="w.items.length" class="card">
      <h3>大盤再跌，大約少多少</h3>
      <table>
        <thead><tr><th>大盤跌</th><th>大約少</th><th>占淨資產</th><th>淨資產剩</th></tr></thead>
        <tbody><tr v-for="c in crashes" :key="c.x"><td>{{ N(c.x * 100, 0) }}%</td><td class="num">{{ c.loss < 0 ? "多 " : "" }}{{ moneyIn(Math.abs(c.loss)) }}</td><td class="num">{{ !w.filled || c.loss < 0 ? "—" : pctText(c.share, 0) }}</td><td class="num" :class="{ warn: w.filled && c.left < 0 }">{{ w.filled ? `${minus(c.left)}${moneyIn(Math.abs(c.left))}` : "—" }}</td></tr></tbody>
      </table>
      <p class="muted small">從現在算起的粗估：台股美股一起跌，個股跟大盤跌一樣多，匯率不變，信貸也不會變少。槓桿 ETF 直接乘倍數：一路跌會比這裡少一點，來回震盪可能比這裡多。</p>
    </section>

    <Terms :keys="['淨資產', '曝險']" />
  </div>

  <Sheet v-if="edit" :title="edit.kind === 'all' ? '一次更新金額' : `${edit.row ? '改' : '加一筆'}${edit.kind === 'loans' ? '信貸' : '現金'}`" :side="wide ? 'center' : 'bottom'" @close="shut">
    <MoneyAll v-if="edit.kind === 'all'" :key="data.rev" ref="formEl" :cash="data.cash || []" :loans="data.loans || []" :today="today" :busy="busy" :err="formErr" @save="saveAll" />
    <MoneyForm v-else ref="formEl" :loan="edit.kind === 'loans'" :row="edit.row" :busy="busy" :err="formErr" @save="saveRow" @remove="removeRow" />
  </Sheet>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { NButton, useDialog } from "naive-ui";
import "../components/holdings/holdings.css";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import MoneyAll from "../components/MoneyAll.vue";
import MoneyForm from "../components/MoneyForm.vue";
import NetHistory from "../components/NetHistory.vue";
import NumField from "../components/NumField.vue";
import Terms from "../components/Terms.vue";
import Sheet from "../components/holdings/Sheet.vue";
import { N } from "../components/market/fmt.js";
import { api, getToday, money } from "../api.js";
import { ask } from "../ask.js";
import { shortDay } from "../dates.js";
import { trackEditing } from "../fields.js";
import { closeDays, moneyIn } from "../holdings.js";
import { useWide } from "../media.js";
import { dropDay, getLog, getMoney, moneyRev, noteDay, saveMoney, settleCash } from "../moneystore.js";
import { todayTaipei } from "../when.js";
import { DROPS, crash, isOld, lineMeans, lines, linesText, missingText, monthText, parts, pctText, planLines, planWhy, roomText, ruleMatch, sameData, staleText, warnings, wealth } from "../wealth.js";
import { dayRow } from "../wealthlog.js";

const UNIT = { exposure_max: "%", cash_min: "%", months_min: "個月" }, MAX = { exposure_max: 1000, cash_min: 100, months_min: 600 };
const dialog = useDialog(), wide = useWide(), today = todayTaipei();
const data = ref(null), holdings = ref([]), now = ref(null), loading = ref(true), error = ref("");
const form = reactive({ exposure_max: null, cash_min: null, months_min: null });
// 風險線欄位換成網站上的；was 有給的話，只換你沒動過的那幾格（別台改的收進來，你打到一半的留著）
const eq = (a, b) => Object.is(a ?? null, b ?? null);
const fill = (was = null) => { for (const k of Object.keys(form)) if (!was || eq(form[k], was[k])) form[k] = data.value.lines[k] ?? null; };

async function load() {
  loading.value = true;
  const [m, h, t] = await Promise.allSettled([getMoney(true), api.get("/holdings"), getToday()]);
  loading.value = false;
  // 持倉讀不到時不能當成沒有股票：整頁的數字都會錯
  const bad = h.status === "rejected" ? `讀不到持倉：${h.reason.message}` : m.status === "rejected" ? `讀不到你填的現金和信貸：${m.reason.message}` : "";
  error.value = bad;
  if (bad) return;
  holdings.value = h.value; data.value = m.value; now.value = t.status === "fulfilled" ? t.value : null;
  fill();
  record();
}
onMounted(load);
// 剛在別的 App 用講的記完、切回來：安靜地重讀一次。正在填的時候不換，存的時候版本不對會擋下來
async function peek() {
  if (document.visibilityState !== "visible" || !data.value || edit.value || edits.value || busy.value) return;
  const [m, h] = await Promise.allSettled([getMoney(true), api.getNow("/holdings")]);
  if (m.status !== "fulfilled" || h.status !== "fulfilled" || edit.value || edits.value || busy.value) return;
  if (m.value.rev === data.value.rev && sameData(h.value, holdings.value)) return;
  holdings.value = h.value; data.value = m.value;
  moneyRev.n += 1; // 紅點跟著重算
  fill(); record();
}
onMounted(() => document.addEventListener("visibilitychange", peek));
onUnmounted(() => document.removeEventListener("visibilitychange", peek));

// 淨資產的變化：先記今天這筆，再把整份讀回來畫；讀不到只有這一塊說讀不到
const log = ref(null), logErr = ref(""), why = computed(() => dayRow(w.value, data.value, today).why || "");
async function record() {
  await noteDay(holdings.value, data.value);
  try { log.value = await getLog(); logErr.value = ""; } catch (e) { log.value ||= []; logErr.value = `讀不到以前的紀錄：${e.message}`; }
}
async function drop(day) {
  if (!(await ask(dialog, `刪掉 ${shortDay(day)} 的紀錄？只影響這張圖，現金和信貸不會動。`, { yes: "刪掉", danger: true }))) return;
  try { log.value = await dropDay(day); logErr.value = ""; } catch (e) { logErr.value = e.message; }
}

const target = computed(() => now.value?.core?.target ?? now.value?.detail?.etf_target ?? null);
const w = computed(() => wealth(holdings.value, data.value)), alloc = computed(() => parts(w.value)), missing = computed(() => missingText(w.value));
const partial = computed(() => [!w.value.cashKnown && "現金", !w.value.loansKnown && "信貸"].filter(Boolean).join("和"));
const plan = computed(() => planLines(target.value, flip.value, w.value.owes)), checks = computed(() => lines(w.value, data.value.lines, plan.value)), crashes = computed(() => DROPS.map((x) => crash(w.value, x)));
const flip = computed(() => !!now.value?.date && (now.value?.core?.switches_30d || []).at(-1)?.date === now.value.date);
const rule = computed(() => ruleMatch(holdings.value, target.value, flip.value ? now.value.date : ""));
const alerts = computed(() => warnings({ holdings: holdings.value, data: data.value, target: target.value, date: now.value?.date, flip: flip.value }));
const lineAlert = computed(() => alerts.value.some((x) => x.key.startsWith("line-"))), stale = computed(() => staleText(data.value, today));
const levered = computed(() => [...new Map(w.value.items.filter((x) => x.lev !== 1).map((x) => [x.id, x.lev]))].map(([id, l]) => `${id} 算 ${l < 0 ? `反向 ${-l}` : l} 倍`));
const closes = computed(() => closeDays(holdings.value));
const usesFx = computed(() => w.value.rate && (w.value.us || data.value.cash?.some((c) => c.ccy === "USD")));
const minus = (x) => (x < 0 ? "−" : "");
const loanText = (c) => [c.rate != null && `年利率 ${c.rate}%`, c.monthly > 0 && `每月還 ${moneyIn(c.monthly)}`, c.end && `還到 ${monthText(c.end)}`].filter(Boolean).join("・");

// ── 存 ──────────────
const edit = ref(null), busy = ref(false), formErr = ref(""), lineErr = ref(""), fillErr = ref("");
const changed = computed(() => Object.keys(form).some((k) => !eq(form[k], data.value.lines[k])));
async function put(change) {
  if (busy.value) return "還在存，等一下";
  busy.value = true;
  try { data.value = await saveMoney(data.value, change); record(); return ""; }
  catch (e) {
    if (e.status !== 409) return e.message;
    const was = data.value.lines;
    try { data.value = await getMoney(true); } catch { return e.message; }
    fill(was);
    // 上一次其實有存到、只是回應斷掉：網站上已經是這次要存的樣子，不要再記一筆
    if (Object.keys(change).every((k) => k === "settled" || sameData(data.value[k], change[k]))) return "";
    return e.message;
  } finally { busy.value = false; }
}
function open(kind, i = null) { formErr.value = ""; sent = []; edit.value = { kind, i, row: i == null ? null : data.value[kind][i] }; }
// 打到一半不小心碰到外面：先問
const formEl = ref(null);
async function shut() { if (!formEl.value?.dirty() || (await ask(dialog, "打的還沒存，要關掉嗎？", { yes: "關掉", no: "繼續填" }))) edit.value = null; }
// 別台剛改過時清單已經換了：用原本那一筆去找，不用第幾個
const at = (list) => list.findIndex((x) => JSON.stringify(x) === JSON.stringify(edit.value.row));
async function change(fn) {
  const { kind, row } = edit.value, list = [...(data.value[kind] || [])], i = row ? at(list) : -1;
  if (row && i < 0) { formErr.value = "這一筆在別台裝置改過或刪掉了，關掉重新看一次"; return; }
  fn(list, i);
  formErr.value = await put({ [kind]: list });
  if (!formErr.value) edit.value = null;
}
// 新增時按過「存」的樣子：回應斷掉其實有存到、改了金額再存，要取代那一筆，不是再多一筆
let sent = [];
const saveRow = (x) => change((list, i) => {
  if (i < 0) i = list.findIndex((y) => sent.some((z) => sameData(y, z)));
  else sent = [];
  if (i >= 0) { list[i] = x; } else list.push(x);
  if (!edit.value.row && !(data.value[edit.value.kind] || []).some((y) => sameData(y, x))) sent.push(x);
});
async function removeRow() {
  if (await ask(dialog, `刪掉 ${edit.value.row.bank} 這一筆？`, { yes: "刪掉", danger: true })) change((list, i) => list.splice(i, 1));
}
// 一次更新：沒改的也算今天看過，日期都換成今天
const count = computed(() => (data.value.cash?.length || 0) + (data.value.loans?.length || 0));
function openAll() { formErr.value = ""; edit.value = { kind: "all" }; }
async function saveAll(x) { formErr.value = await put({ ...x, ...(data.value.unsettled && { settled: data.value.unsettled.upto }) }); if (!formErr.value) edit.value = null; }
// 買賣的錢已經反映在現金裡了：不再問
const asking = ref(false), askErr = ref("");
async function settled() {
  asking.value = true; askErr.value = "";
  try { data.value = await settleCash(data.value.unsettled); record(); } catch (e) { askErr.value = e.message; }
  asking.value = false;
}
async function none(kind) { const bad = await put({ [kind]: [] }); fillErr.value = bad; }
async function saveLines() {
  lineErr.value = "";
  const v = { ...form };
  if (Object.values(v).some((x) => Number.isNaN(x) || x === 0)) { lineErr.value = "數字要大於 0；要照策略就清空"; return; }
  lineErr.value = await put({ lines: v });
  if (!lineErr.value) { fill(); edits.value = false; }
}
const edits = ref(false);
function noEdits() { lineErr.value = ""; fill(); edits.value = false; }
trackEditing(() => !!edit.value || (!!data.value && changed.value));
</script>

<style scoped>
.wealth p { margin: 0; }
.wealth .card { display: grid; gap: 8px; align-content: start; }
.wealth .warn { color: var(--warn); }
.wealth .small { font-size: var(--fs-small); line-height: 18px; }
.wealth .now { gap: 6px; }
.stack { display: flex; gap: 2px; height: 12px; border-radius: 6px; overflow: hidden; margin-top: 4px; }
.stack i { display: block; height: 100%; min-width: 2px; }
i.tw { background: var(--c1); } i.us { background: var(--c5); } i.cash { background: var(--c3); }
.alloc { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; max-width: 520px; }
.alloc li { display: grid; grid-template-columns: 10px 3em 1fr 3.5em; gap: 8px; align-items: center; }
.alloc li > i { width: 10px; height: 10px; border-radius: 3px; }
.alloc li > :nth-child(n + 3) { text-align: right; }
.rowhead { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.wealth .line { display: flex; justify-content: space-between; gap: 12px; width: 100%; min-height: 48px; padding: 8px 0; border: 0; border-top: 1px solid var(--line); border-radius: 0; background: none; text-align: left; align-items: center; }
.wealth .line i { display: block; font-style: normal; font-size: var(--fs-small); line-height: 18px; }
.wealth .line > span:first-child { flex: 1; min-width: 0; }
.line .r { text-align: right; white-space: nowrap; }
.line .chev { color: var(--accent); font-size: var(--fs-small); }
.acts { display: flex; align-items: center; gap: 8px; margin-top: 4px; }
.wealth .foot { margin: -4px 4px 12px; }
.wealth .all { margin: -4px 4px 12px; }
.setlines { display: grid; gap: 14px; }
.setline { display: grid; gap: 2px; padding-top: 10px; border-top: 1px solid var(--line); }
.setline summary { color: var(--accent); font-size: var(--fs-small); min-height: 44px; display: flex; align-items: center; cursor: pointer; }
.setline details p { margin-bottom: 6px; max-width: 60em; }
.setlines .n-button { min-width: 140px; }
</style>
