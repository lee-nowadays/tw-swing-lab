<!-- 資產（使用者 12/26）：台股、美股、各家銀行的現金、信貸放在一起，算淨資產和實際曝險，再和你自己設的風險線、規則的狀態比。
     只講事實，不說該買賣什麼；金額自己填，不連銀行。 -->
<template>
  <MeTabs />
  <h1 class="hide">資產</h1>
  <Loading v-if="loading && !data" />
  <div v-else-if="error" class="card error" role="alert">{{ error }}　<NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk wealth">
    <!-- 要提醒的：超過自己設的線、和規則不一樣 -->
    <section v-if="warns.length" class="alertbox" aria-label="提醒">
      <p v-for="x in warns" :key="x.key">{{ x.text }}</p>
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

    <div class="grid2">
      <section class="card">
        <div class="rowhead"><h3>各家銀行的現金</h3><b v-if="data.cash?.length" class="num">{{ moneyIn(w.cash) }}</b></div>
        <p v-if="!data.cash" class="muted">還沒填。活存、定存、外幣都算，一家一筆。</p>
        <p v-else-if="!data.cash.length" class="muted">你說沒有現金。</p>
        <button v-for="(c, i) in data.cash || []" :key="i" type="button" class="line" :aria-label="`改 ${c.bank}`" @click="open('cash', i)">
          <span>{{ c.bank }}<i v-if="oldText(c, today)" class="muted">{{ oldText(c, today) }}</i></span>
          <span class="num r">{{ moneyIn(c.amount, c.ccy === "USD" ? "US$" : "NT$") }}<i v-if="c.ccy === 'USD' && w.rate" class="muted">約 {{ moneyIn(c.amount * w.rate) }}</i></span>
        </button>
        <div class="acts"><NButton @click="open('cash')">加一筆現金</NButton><NButton v-if="!data.cash" quaternary :disabled="busy" @click="none('cash')">沒有</NButton></div>
      </section>
      <section class="card">
        <div class="rowhead"><h3>信貸</h3><b v-if="data.loans?.length" class="num">{{ moneyIn(w.debt) }}</b></div>
        <p v-if="!data.loans" class="muted">還沒填。一筆信貸記一筆，填現在還剩的本金。</p>
        <p v-else-if="!data.loans.length" class="muted">沒有信貸。</p>
        <button v-for="(c, i) in data.loans || []" :key="i" type="button" class="line" :aria-label="`改 ${c.bank}`" @click="open('loans', i)">
          <span>{{ c.bank }}<i class="muted">{{ loanText(c) }}</i><i v-if="oldText(c, today, true)" class="warn">{{ oldText(c, today, true) }}</i></span>
          <span class="num r">{{ moneyIn(c.left) }}</span>
        </button>
        <p v-if="w.owes && (w.monthly || w.interest)" class="muted small num">{{ [w.monthly && `每月一共還 ${moneyIn(w.monthly)}`, w.interest && `一年利息大約 ${moneyIn(w.interest)}`].filter(Boolean).join("，") }}{{ w.noRate.length && w.interest ? `（${w.noRate.join("、")} 沒填利率，沒算）` : "" }}。</p>
        <div class="acts"><NButton @click="open('loans')">加一筆信貸</NButton><NButton v-if="!data.loans" quaternary :disabled="busy" @click="none('loans')">沒有</NButton></div>
      </section>
    </div>
    <p v-if="fillErr" class="error foot" role="alert">{{ fillErr }}</p>
    <p class="muted foot">自己填，不連銀行，也不用填帳號。金額只存在這個要登入的網站，沒有放進每天的備份。</p>

    <div class="tiles">
      <div class="tile"><div class="k">實際曝險（跟淨資產比）</div><div class="v">{{ w.ratio == null ? "—" : `${N(w.ratio * 100, 0)}%` }}</div>
        <div class="d">{{ w.net > 0 ? "" : "負債比資產多，算不出幾 %。" }}等於有 {{ moneyIn(w.exposure) }} 跟著大盤漲跌{{ levered.length ? `（${levered.join("、")}）` : "" }}</div></div>
      <div class="tile"><div class="k">現金夠付幾個月信貸</div><div class="v">{{ !w.owes ? "—" : w.months == null ? "—" : `${N(w.months, 1)} 個月` }}</div>
        <div class="d">{{ !w.loansKnown ? "先填信貸" : !w.owes ? "沒有信貸" : !w.cashKnown ? "先填現金" : w.months == null ? `${w.noMonthly.join("、")} 沒填每月還多少` : "只算還信貸，沒算生活費" }}</div></div>
    </div>

    <section v-if="w.items.length" class="card">
      <h3>大盤再跌，大約少多少</h3>
      <table>
        <thead><tr><th>大盤跌</th><th>大約少</th><th>占淨資產</th><th>淨資產剩</th></tr></thead>
        <tbody><tr v-for="c in crashes" :key="c.x"><td>{{ N(c.x * 100, 0) }}%</td><td class="num">{{ moneyIn(c.loss) }}</td><td class="num">{{ c.share == null ? "—" : `${N(c.share * 100, 0)}%` }}</td><td class="num" :class="{ warn: c.left < 0 }">{{ minus(c.left) }}{{ moneyIn(Math.abs(c.left)) }}</td></tr></tbody>
      </table>
      <p class="muted small">從現在算起的粗估：台股美股一起跌，個股當成跟大盤跌一樣多，槓桿 ETF 直接乘倍數（跌很深時會跟實際差比較多）。現金不變，信貸也不會變少。</p>
    </section>

    <section class="card">
      <h3>我的風險線</h3>
      <p class="muted">數字你自己定，超過了這裡和今天頁會提醒。不填就不比。</p>
      <form class="setlines" @submit.prevent="saveLines">
        <div v-for="l in checks" :key="l.key" class="setline">
          <NumField v-model="form[l.key]" :label="l.name" :unit="UNIT[l.key]" placeholder="沒設" :max="MAX[l.key]" />
          <div><span class="muted">現在</span> <b class="num" :class="{ warn: l.state === 'over' }">{{ l.nowText }}</b>
            <span v-if="l.state === 'over'" class="warn small">{{ l.key === "exposure_max" ? "超過" : "不夠" }}</span><span v-else-if="l.state === 'ok'" class="muted">在線內</span>
            <p v-if="l.key === 'exposure_max' && lineMeans(form.exposure_max)" class="muted small">{{ lineMeans(form.exposure_max) }}</p></div>
        </div>
        <p v-if="lineErr" class="error" role="alert">{{ lineErr }}</p>
        <NButton v-if="changed" type="primary" attr-type="submit" :loading="busy">存風險線</NButton>
      </form>
    </section>

    <section class="card">
      <h3>跟 ETF 換檔規則一樣嗎</h3>
      <p><b :class="{ warn: rule.state === 'off' }">{{ { ok: "一致", off: "不一致", na: "沒有可以比的", wait: "還不知道" }[rule.state] }}</b></p>
      <p class="muted">{{ rule.text }}</p>
    </section>
    <Terms :keys="['曝險']" />
  </div>

  <Sheet v-if="edit" :title="`${edit.row ? '改' : '加一筆'}${edit.kind === 'loans' ? '信貸' : '現金'}`" :side="wide ? 'center' : 'bottom'" @close="edit = null">
    <MoneyForm :loan="edit.kind === 'loans'" :row="edit.row" :busy="busy" :err="formErr" @save="saveRow" @remove="removeRow" />
  </Sheet>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { NButton, useDialog } from "naive-ui";
import "../components/holdings/holdings.css";
import Loading from "../components/Loading.vue";
import MeTabs from "../components/MeTabs.vue";
import MoneyForm from "../components/MoneyForm.vue";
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
import { getMoney, saveMoney } from "../moneystore.js";
import { todayTaipei } from "../when.js";
import { DROPS, crash, lineMeans, lines, missingText, monthText, oldText, parts, ruleMatch, warnings, wealth } from "../wealth.js";

const UNIT = { exposure_max: "%", cash_min: "%", months_min: "個月" }, MAX = { exposure_max: 1000, cash_min: 100, months_min: 600 };
const dialog = useDialog(), wide = useWide(), today = todayTaipei();
const data = ref(null), holdings = ref([]), now = ref(null), loading = ref(true), error = ref("");
const form = reactive({ exposure_max: null, cash_min: null, months_min: null });
const fill = () => Object.assign(form, data.value.lines);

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
}
onMounted(load);

const target = computed(() => now.value?.core?.target ?? now.value?.detail?.etf_target ?? null);
const w = computed(() => wealth(holdings.value, data.value)), alloc = computed(() => parts(w.value)), missing = computed(() => missingText(w.value));
const partial = computed(() => [!w.value.cashKnown && "現金", !w.value.loansKnown && "信貸"].filter(Boolean).join("和"));
const checks = computed(() => lines(w.value, data.value.lines)), crashes = computed(() => DROPS.map((x) => crash(w.value, x)));
const rule = computed(() => ruleMatch(holdings.value, target.value, now.value?.date));
const warns = computed(() => warnings({ holdings: holdings.value, data: data.value, target: target.value, date: now.value?.date }));
const levered = computed(() => [...new Map(w.value.items.filter((x) => x.lev !== 1).map((x) => [x.id, x.lev]))].map(([id, l]) => `${id} 算 ${l < 0 ? `反向 ${-l}` : l} 倍`));
const closes = computed(() => closeDays(holdings.value));
const usesFx = computed(() => w.value.rate && (w.value.us || data.value.cash?.some((c) => c.ccy === "USD")));
const minus = (x) => (x < 0 ? "−" : "");
const loanText = (c) => [c.rate != null && `年利率 ${c.rate}%`, c.monthly > 0 && `每月還 ${moneyIn(c.monthly)}`, c.end && `還到 ${monthText(c.end)}`].filter(Boolean).join("・");

// ── 存 ──────────────
const edit = ref(null), busy = ref(false), formErr = ref(""), lineErr = ref(""), fillErr = ref("");
const changed = computed(() => Object.keys(form).some((k) => !Object.is(form[k] ?? null, data.value.lines[k] ?? null)));
async function put(change) {
  if (busy.value) return "還在存，等一下";
  busy.value = true;
  try { data.value = await saveMoney(data.value, change); return ""; }
  catch (e) {
    if (e.status === 409) { try { data.value = await getMoney(true); if (!("lines" in change)) fill(); } catch { /* 下面照樣說沒存到 */ } }
    return e.message;
  } finally { busy.value = false; }
}
function open(kind, i = null) { formErr.value = ""; edit.value = { kind, i, row: i == null ? null : data.value[kind][i] }; }
// 別台剛改過時清單已經換了：用原本那一筆去找，不用第幾個
const at = (list) => list.findIndex((x) => JSON.stringify(x) === JSON.stringify(edit.value.row));
async function change(fn) {
  const { kind, row } = edit.value, list = [...(data.value[kind] || [])], i = row ? at(list) : -1;
  if (row && i < 0) { formErr.value = "這一筆在別台裝置改過或刪掉了，關掉重新看一次"; return; }
  fn(list, i);
  formErr.value = await put({ [kind]: list });
  if (!formErr.value) edit.value = null;
}
const saveRow = (x) => change((list, i) => { if (i < 0) list.push(x); else list[i] = x; });
async function removeRow() {
  if (await ask(dialog, `刪掉 ${edit.value.row.bank} 這一筆？`, { yes: "刪掉", danger: true })) change((list, i) => list.splice(i, 1));
}
async function none(kind) { const bad = await put({ [kind]: [] }); fillErr.value = bad; }
async function saveLines() {
  lineErr.value = "";
  const v = { ...form };
  if (Object.values(v).some((x) => Number.isNaN(x) || x === 0)) { lineErr.value = "數字要大於 0；不想設就清空"; return; }
  lineErr.value = await put({ lines: v });
  if (!lineErr.value) fill();
}
trackEditing(() => !!edit.value || (!!data.value && changed.value));
</script>

<style scoped>
.wealth p { margin: 0; }
.wealth .card { display: grid; gap: 8px; align-content: start; }
.wealth .warn { color: var(--warn); }
.wealth .small { font-size: var(--fs-small); line-height: 18px; }
.alertbox { display: grid; gap: 6px; margin-bottom: 12px; padding: 12px 14px; border-radius: var(--r-card); color: var(--warn); font-weight: 600;
  background: color-mix(in srgb, var(--warn) 12%, transparent); border: 1px solid color-mix(in srgb, var(--warn) 35%, transparent); }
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
.line .r { text-align: right; white-space: nowrap; }
.acts { display: flex; gap: 8px; margin-top: 4px; }
.wealth .foot { margin: -4px 4px 12px; }
.setlines { display: grid; gap: 14px; }
.setline { display: grid; grid-template-columns: minmax(0, 170px) minmax(0, 1fr); gap: 4px 14px; align-items: end; }
.setline > div:last-child { min-height: 44px; display: flex; flex-wrap: wrap; align-items: center; align-content: center; gap: 0 10px; }
.setline p { flex-basis: 100%; }
.setlines > .n-button { justify-self: start; min-width: 140px; }
</style>
