<!-- 資產（使用者 12/26）：台股、美股、各家銀行的現金、信貸放在一起，算淨資產和實際曝險，再和照策略訂的風險線、規則的狀態比。
     只講事實，不說該買賣什麼；金額自己填，不連銀行，也不放進每天的備份。
     12/27 照他的券商 App 重排：上面摘要、下面一筆一列；說明句都收進「怎麼算的」（docs/design-rules.md）。 -->
<template>
  <MeTabs />
  <h1 class="hide">資產</h1>
  <SayBox />
  <Loading v-if="loading && !data" />
  <div v-else-if="error" class="card error" role="alert">{{ error }}　<NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk wealth">
    <!-- 摘要：照他的券商 App 排，一個大數字、下面幾格。信貸是一格，不寫成「扣掉信貸多少」（使用者 12/27） -->
    <section class="card" aria-label="淨資產">
      <div class="rowhead"><h2>{{ blank ? "股票市值" : `淨資產${partial ? `（還沒填${partial}）` : ""}` }}</h2><span v-if="asOf" class="muted num">{{ asOf }}</span></div>
      <p class="money-big">{{ minus(w.net) }}<span class="cur">NT$</span>{{ money(Math.abs(w.net)) }}</p>
      <div v-if="alloc.length" class="stack" aria-hidden="true"><i v-for="p in alloc" :key="p.key" :class="p.key" :style="{ width: `${p.width}%` }" /></div>
      <table v-if="!blank" class="sumup">
        <tbody><tr v-for="b in boxes" :key="b.key" :class="b.key"><td><i :class="b.key" aria-hidden="true" />{{ b.name }}</td><td class="num">{{ b.pct == null ? "" : `${b.pct}%` }}</td><td class="num"><b>{{ b.text }}</b></td></tr></tbody>
      </table>
      <p v-if="missing" class="warn small">{{ missing }}。</p>
    </section>

    <!-- 要看一下的事：真的有才出現。超過風險線、跟規則不一樣的在下面那張表用顏色標，不再寫一次 -->
    <section v-if="asks.length || stale" class="card now" aria-label="要看一下">
      <template v-for="x in asks" :key="x.key"><p class="warn">{{ x.text }}</p>
        <div v-if="x.key === 'cash-ask'" class="acts"><NButton :loading="asking" @click="settled">現金改好了</NButton><NButton v-if="count" quaternary @click="openAll">一次更新金額</NButton><span v-if="askErr" class="error" role="alert">{{ askErr }}</span></div></template>
      <p v-if="stale" class="warn">{{ stale }}</p>
      <div v-if="stale && !data.unsettled" class="acts"><NButton @click="openAll">一次更新金額</NButton></div>
    </section>

    <section class="card">
      <h2>風險線（暫定）</h2>
      <table class="risk">
        <thead><tr><th /><th>你現在</th><th>標準</th></tr></thead>
        <tbody>
          <tr v-for="l in shownLines" :key="l.key"><td>{{ NAME[l.key] }}</td><td class="num" :class="{ warn: l.state === 'over' }"><b>{{ l.wait ? "—" : nowOf(l) }}</b></td><td class="num">{{ limitText(l) }}</td></tr>
          <tr><td>0050 或正二</td><td class="num" :class="{ warn: rule.state === 'off' }"><b>{{ rule.mine || "都沒有" }}</b></td><td class="num">{{ target ? `只拿 ${target}` : "讀不到" }}</td></tr>
        </tbody>
      </table>
      <details class="how"><summary>怎麼算的</summary>
        <p v-if="w.ratio != null">「大盤跌 10%，淨資產少幾 %」就是實際曝險的十分之一，你現在的實際曝險是 {{ pctText(w.ratio) }}。</p>
        <p>實際曝險＝股票市值（正二算 2 倍）除以淨資產{{ levered.length ? `，${levered.join("、")}` : "" }}。借來的錢也算在現金裡，付信貸沒算生活費。拿來對照，不是叫你買賣；在線內也不代表安全。</p>
        <template v-for="l in checks" :key="l.key">
          <h4>{{ l.name }}{{ l.mine && plan[l.key] ? `（照策略是 ${plan[l.key]}${l.key === "months_min" ? " 個月" : "%"}）` : "" }}</h4>
          <p v-if="roomText(w, l)">{{ roomText(w, l) }}。</p>
          <p v-for="t in planWhy(l.key, target, plan)" :key="t">{{ t }}</p>
          <p v-if="l.key === 'exposure_max' && l.limit">{{ lineMeans(l.limit) }}。</p>
        </template>
        <div v-if="!edits" class="acts"><NButton @click="edits = true">自己改數字</NButton></div>
      </details>
      <form v-if="edits" class="setlines" @submit.prevent="saveLines">
        <NumField v-for="l in checks" :key="l.key" v-model="form[l.key]" :label="l.name" :unit="UNIT[l.key]" :placeholder="plan[l.key] ? `空白就照策略：${plan[l.key]}` : '空白就不訂'" :max="MAX[l.key]" />
        <p v-if="lineErr" class="error" role="alert">{{ lineErr }}</p>
        <div class="acts"><NButton type="primary" attr-type="submit" :loading="busy" :disabled="!changed">存</NButton><NButton quaternary @click="noEdits">取消</NButton><span v-if="changed" class="warn small">改了還沒存</span></div>
      </form>
    </section>

    <div class="grid2">
      <section class="card book">
        <div class="rowhead"><h2>現金</h2><b v-if="data.cash" class="num">{{ moneyIn(w.cash) }}</b></div>
        <button v-for="(c, i) in data.cash || []" :key="i" type="button" class="line cash" :aria-label="`改 ${c.bank}`" @click="open('cash', i)">
          <span>{{ c.bank }}</span><span class="num" :class="isOld(c, today) ? 'warn' : 'muted'">{{ shortDay(c.on) }}</span><b class="num">{{ c.ccy === "USD" ? moneyIn(c.amount, "US$") : money(c.amount) }}</b>
        </button>
        <div class="acts"><NButton @click="open('cash')">加一筆現金</NButton><NButton v-if="!data.cash" :disabled="busy" @click="none('cash')">我沒有現金</NButton></div>
      </section>
      <section class="card book">
        <div class="rowhead"><h2>信貸</h2><b v-if="data.loans" class="num">{{ moneyIn(w.debt) }}</b></div>
        <template v-if="data.loans?.length">
          <div class="line loan head" aria-hidden="true"><span>銀行</span><span>還剩</span><span>每月還</span><span>年利率</span><span>還到</span></div>
          <button v-for="(c, i) in data.loans" :key="i" type="button" class="line loan" :aria-label="`改 ${c.bank}，還剩 ${moneyIn(c.left)}`" @click="open('loans', i)">
            <span>{{ c.bank }}<i v-if="isOld(c, today)" class="warn">{{ shortDay(c.on) }}</i></span><b class="num">{{ money(c.left) }}</b><span class="num">{{ c.monthly > 0 ? money(c.monthly) : "—" }}</span><span class="num">{{ c.rate == null ? "—" : `${c.rate}%` }}</span><span class="num">{{ monthText(c.end) || "—" }}</span>
          </button>
          <div v-if="data.loans.length > 1" class="line loan sum"><span>合計</span><b class="num">{{ money(w.debt) }}</b><span class="num">{{ w.monthly ? money(w.monthly) : "—" }}</span><span /><span /></div>
        </template>
        <div class="acts"><NButton @click="open('loans')">加一筆信貸</NButton><NButton v-if="!data.loans" :disabled="busy" @click="none('loans')">我沒有信貸</NButton></div>
      </section>
    </div>
    <p v-if="fillErr" class="error foot" role="alert">{{ fillErr }}</p>
    <div v-if="count && !stale && !data.unsettled" class="acts all"><NButton @click="openAll">一次更新金額</NButton></div>

    <section v-if="w.items.length" class="card">
      <h2>如果大盤下跌</h2>
      <table>
        <thead><tr><th>大盤跌</th><th>大約少</th><th v-if="w.filled">淨資產剩</th></tr></thead>
        <tbody><tr v-for="c in crashes" :key="c.x"><td>{{ N(c.x * 100, 0) }}%</td><td class="num">{{ c.loss < 0 ? "多 " : "" }}{{ moneyIn(Math.abs(c.loss)) }}</td><td v-if="w.filled" class="num" :class="{ warn: c.left < 0 }">{{ minus(c.left) }}{{ moneyIn(Math.abs(c.left)) }}</td></tr></tbody>
      </table>
      <details class="how"><summary>怎麼算的</summary><p>台股美股一起跌，個股跟大盤跌一樣多，匯率不變，信貸也不會變少。槓桿 ETF 直接乘倍數：一路跌會比這裡少一點，來回震盪可能比這裡多。</p></details>
    </section>

    <NetHistory v-if="log && (log.length > 1 || logErr)" :days="log" :today="today" :why="why" :err="logErr" @drop="drop" />
    <Terms :keys="['淨資產', '曝險']" v-if="full.on" />
  </div>

  <Sheet v-if="edit" :title="edit.kind === 'all' ? '一次更新金額' : `${edit.row ? '改' : '加一筆'}${edit.kind === 'loans' ? '信貸' : '現金'}`" :side="wide ? 'center' : 'bottom'" @close="shut">
    <MoneyAll v-if="edit.kind === 'all'" :key="data.rev" ref="formEl" :cash="data.cash || []" :loans="data.loans || []" :today="today" :busy="busy" :err="formErr" :due="data.unsettled?.due || ''" @save="saveAll" />
    <MoneyForm v-else ref="formEl" :loan="edit.kind === 'loans'" :row="edit.row" :busy="busy" :err="formErr" :due="data.unsettled?.due || ''" @save="saveRow" @remove="removeRow" />
  </Sheet>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { NButton, useDialog } from "naive-ui";
import "../components/holdings/holdings.css";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import SayBox from "../components/SayBox.vue";
import MoneyAll from "../components/MoneyAll.vue";
import MoneyForm from "../components/MoneyForm.vue";
import NetHistory from "../components/NetHistory.vue";
import NumField from "../components/NumField.vue";
import Terms from "../components/Terms.vue";
import { full } from "../full.js";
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
import { DROPS, crash, isOld, lineMeans, lines, missingText, monthText, parts, pctText, planLines, planWhy, roomText, ruleMatch, sameData, staleText, tenth, warnings, wealth } from "../wealth.js";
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
const blank = computed(() => !w.value.cashKnown && !w.value.loansKnown); // 現金和信貸都還沒填：這個數字只是股票，不叫淨資產
const plan = computed(() => planLines(target.value, flip.value, w.value.owes)), checks = computed(() => lines(w.value, data.value.lines, plan.value)), crashes = computed(() => DROPS.map((x) => crash(w.value, x)));
const flip = computed(() => !!now.value?.date && (now.value?.core?.switches_30d || []).at(-1)?.date === now.value.date);
const rule = computed(() => ruleMatch(holdings.value, target.value, flip.value ? now.value.date : ""));
const alerts = computed(() => warnings({ holdings: holdings.value, data: data.value, target: target.value, date: now.value?.date, flip: flip.value }));
const asks = computed(() => alerts.value.filter((x) => ["cash-ask", "line-wait"].includes(x.key)));
const stale = computed(() => staleText(data.value, today));
const levered = computed(() => [...new Map(w.value.items.filter((x) => x.lev !== 1).map((x) => [x.id, x.lev]))].map(([id, l]) => `${id} 算 ${l < 0 ? `反向 ${-l}` : l} 倍`));
const usesFx = computed(() => w.value.rate && (w.value.us || data.value.cash?.some((c) => c.ccy === "USD")));
const asOf = computed(() => [closeDays(holdings.value) && `${closeDays(holdings.value)} 收盤`, usesFx.value && `1 美元 ${w.value.rate.toFixed(2)}`].filter(Boolean).join("，"));
// 摘要：台股、美股（有才放）、現金，合計，再減信貸。照順序加減就是上面的淨資產，百分比也看得出是占哪個數字
const boxes = computed(() => {
  const x = w.value, pct = Object.fromEntries(alloc.value.map((p) => [p.key, p.pct]));
  return [["tw", "台股", x.tw, true], ["us", "美股", x.us, true], ["cash", "現金", x.cash, x.cashKnown], ["debt", "信貸", -x.debt, x.loansKnown]]
    .filter(([key, , v]) => key !== "us" || v > 0)
    .flatMap(([key, name, v, known]) => [...(key === "debt" ? [{ key: "all", name: "合計", pct: x.assets > 0 ? 100 : null, text: money(x.assets) }] : []),
      { key, name, pct: pct[key], text: known ? `${minus(v)}${money(Math.abs(v))}` : "還沒填" }]);
});
// 風險線那張表：沒訂的那條不列；你改過的寫出來
const NAME = { exposure_max: "如果大盤跌 10%，淨資產少", cash_min: "現金占總資產", months_min: "現金夠付信貸" };
const shownLines = computed(() => checks.value.filter((l) => l.state !== "unset" && !(blank.value && l.wait)));
const nowOf = (l) => (l.key === "exposure_max" && w.value.ratio != null ? tenth(w.value.ratio) : l.nowText);
const limitText = (l) => (l.limit == null ? "—" : `${Number((l.key === "exposure_max" ? l.limit / 10 : Number(l.limit)).toFixed(1))}${l.key === "months_min" ? " 個月以上" : l.key === "cash_min" ? "% 以上" : "% 以下"}${l.mine ? "（你改的）" : ""}`);
const minus = (x) => (x < 0 ? "−" : "");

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
.wealth .card { display: grid; gap: 10px; align-content: start; }
.wealth h2 { margin: 0; }
.wealth .warn { color: var(--warn); }
.wealth .small { font-size: var(--fs-small); line-height: 18px; }
.rowhead { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.rowhead > b { font-size: var(--fs-title); }
.stack { display: flex; gap: 2px; height: 8px; border-radius: 4px; overflow: hidden; }
.stack i { display: block; height: 100%; min-width: 2px; }
i.tw { background: var(--c1); } i.us { background: var(--c5); } i.cash { background: var(--c3); }
/* 摘要那幾列 */
.wealth .sumup td { padding-block: 7px; border: 0; }
.wealth .sumup .all td { border-top: 1px solid var(--line); }
.sumup i { display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 8px; }
.sumup b { font-weight: 600; font-size: 1rem; }
/* 一筆一列，欄位名稱只在最上面寫一次 */
.book { gap: 0; }
.book .rowhead { padding-bottom: 10px; }
.wealth .line { display: grid; gap: 8px; align-items: center; width: 100%; min-height: 48px; padding: 6px 0; border: 0; border-top: 1px solid var(--line); border-radius: 0; background: none; color: inherit; font: inherit; text-align: left; }
.wealth .cash { grid-template-columns: minmax(0, 1fr) auto minmax(6.5em, auto); }
.wealth .loan { grid-template-columns: minmax(0, 1fr) 68px 50px 42px 52px; font-size: 14px; }
.wealth .line > :nth-child(n + 2) { text-align: right; white-space: nowrap; }
.wealth .line b { font-weight: 600; }
.wealth .line i { display: block; font-style: normal; font-size: var(--fs-micro); }
.wealth .head { min-height: 30px; color: var(--muted); font-size: var(--fs-micro); }
@media (max-width: 374px) { .wealth .loan { font-size: var(--fs-micro); gap: 4px; grid-template-columns: minmax(0, 1fr) 60px 44px 38px 46px; } }
.book .acts { padding-top: 10px; border-top: 1px solid var(--line); }
.acts { display: flex; align-items: center; gap: 8px; }
.wealth .foot, .wealth .all { margin: -4px 4px 12px; }
.wealth table { font-size: var(--fs-body); }
.wealth table :is(th, td):first-child { padding-left: 0; } .wealth table :is(th, td):last-child { padding-right: 0; }
.wealth tbody tr:last-child td { border-bottom: 0; }
.risk th:nth-child(3), .risk td:nth-child(3) { color: var(--muted); }
.risk td:first-child { white-space: normal; }
.how summary { color: var(--accent); font-size: var(--fs-small); min-height: 44px; display: flex; align-items: center; cursor: pointer; margin: -10px 0; }
.how p, .how h4 { margin: 8px 0 0; max-width: 60em; font-size: var(--fs-small); line-height: 20px; }
.how .acts { margin-top: 12px; }
.setlines { display: grid; gap: 14px; }
.setlines .n-button { min-width: 140px; }
</style>
