<!-- 隔日沖的細節（模擬帳戶頁「看一個帳戶」裡面）：數字格、走勢、一天一列的紀錄、換個成本差多少、怎麼算的 -->
<template>
  <div>
    <template v-if="!row.waiting">
      <dl class="nums">
        <div v-for="x in nums" :key="x.k"><dt>{{ x.k }}</dt><dd class="num" :class="x.c">{{ x.v }}</dd></div>
      </dl>

      <template v-if="series.length">
        <div class="keys"><span class="on">{{ row.name }} {{ pct(row.return, 2) }}</span><span v-if="series.length > 1">一直拿 0050 {{ pct(row.base, 2) }}</span></div>
        <LineChart :series="series" :height="200" money />
      </template>

      <table v-if="days.length" class="log">
        <thead><tr><th>買進日</th><th>股票</th><th>買</th><th>賣</th><th>扣費後</th></tr></thead>
        <tbody>
          <tr v-for="r in shown" :key="r.date">
            <td class="num">{{ md(r.date) }}</td>
            <td v-if="r.stock_id" class="who"><RouterLink :to="`/stock/${r.stock_id}`">{{ r.stock_id }} <span class="nm">{{ r.name }}</span></RouterLink><span v-if="r.flag" class="chip flag">{{ r.flag }}</span></td>
            <template v-if="r.traded">
              <td class="num">{{ price(r.buy) }}</td>
              <td v-if="r.sell == null" colspan="2" class="off">還沒賣</td>
              <template v-else>
                <td class="num">{{ price(r.sell) }}<span v-if="r.late" class="late">{{ md(r.sell_date) }} 才賣</span><span v-if="r.forced" class="late">賣不掉，打 9 折算</span></td>
                <td class="num" :class="sign(r.net, 2)">{{ pct(r.net, 2) }}</td>
              </template>
            </template>
            <td v-else :colspan="r.stock_id ? 3 : 4" class="off" :class="{ warn: r.status === 'missed' }">{{ r.text }}</td>
          </tr>
        </tbody>
      </table>
      <NButton v-if="days.length > shown.length" block secondary class="more" @click="limit += 30">看更早的</NButton>

      <table v-if="compare.length > 1" class="cmp">
        <thead><tr><th>如果</th><th>每筆平均</th><th>報酬</th></tr></thead>
        <tbody>
          <tr v-for="x in compare" :key="x.id"><td>{{ x.name }}</td><td class="num" :class="sign(x.avg_net, 2)">{{ pct(x.avg_net, 2) }}</td><td class="num" :class="sign(x.return, 2)">{{ pct(x.return, 2) }}</td></tr>
        </tbody>
      </table>
    </template>

    <details class="how">
      <summary>隔日沖怎麼做</summary>
      <ul>
        <li v-if="ended">{{ o.state_text }}</li>
        <li>假錢，不會真的下單。還不知道會不會賺。</li>
        <li>每個交易日用電腦從成交夠多的股票裡，猜隔天開盤會漲最多的 1 檔，收盤買、隔天開盤賣。沒有一檔猜得到會漲超過 0.7% 就不買。</li>
        <li>只用當天 13:24 以前的股價來猜，晚上算好，隔天開盤前存起來。哪天沒跑成就空著，之後不補。<template v-if="!row.waiting">到現在 {{ o.main.missed ?? 0 }} 天沒跑成、{{ o.main.not_filled ?? 0 }} 次鎖漲停沒買到。</template></li>
        <li>賺賠都扣掉手續費（6 折）、證交稅，和買貴一點、賣便宜一點的差價，一趟共 0.671%。</li>
        <li>開盤跌停賣不掉就收盤賣，再不行就等隔天。停牌或下市，等 10 個交易日還賣不掉，照最後收盤價打 9 折算。</li>
        <li>{{ judge }}看結果，要賣滿 200 筆；不夠就再等，最多到開始後 18 個月。從最高點跌 45%，或賣滿 100 筆還明顯在賠，就提早停。</li>
        <li>就算過關，真的拿錢買也不一定一樣：當下來不來得及算、收盤買不買得到，都還沒試過。</li>
      </ul>
    </details>
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, ref } from "vue";
import LineChart from "./LineChart.vue";
import { pct, price, sign } from "../api.js";
import { shortDay } from "../dates.js";
import { compareRows, overnightDays, overnightSeries } from "../overnight.js";

// o＝/api/overnight；row＝狀態卡的那一列（overnightRow）
const props = defineProps({ o: { type: Object, required: true }, row: { type: Object, required: true }, capital: { type: Number, default: 0 } });
const md = (s) => (s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : "—");
const nums = computed(() => {
  const m = props.o.main, up = (x) => ({ v: pct(x, 2), c: sign(x, 2) });
  return [
    { k: "勝率", v: m.win_rate == null ? "—" : `${(m.win_rate * 100).toFixed(1)}%` },
    { k: "賺的時候平均", ...up(m.avg_win) },
    { k: "賠的時候平均", ...up(m.avg_loss) },
    { k: "每筆平均", ...up(m.avg_net) },
    { k: "從高點最多跌", ...up(m.max_drawdown) },
    { k: "賣掉", v: `${m.closed ?? 0} 筆` },
  ];
});
// 有結果了（過、沒過、已停、分不出來）：後端寫的那句放最前面
const ended = computed(() => !!props.o.state_text && !["waiting", "running"].includes(props.o.state));
const judge = computed(() => (props.o.judge_on && !ended.value ? `${shortDay(props.o.judge_on)} ` : "開始滿 12 個月"));
const series = computed(() => overnightSeries(props.o, props.capital));
const days = computed(() => overnightDays(props.o.rows));
const limit = ref(10);
const shown = computed(() => days.value.slice(0, limit.value));
const compare = computed(() => compareRows(props.o));
</script>

<style scoped>
.nums { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px 8px; margin: 4px 0 18px; }
.nums dt { color: var(--muted); font-size: var(--fs-micro); }
.nums dd { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 600; }
.keys { display: flex; gap: 14px; font-size: var(--fs-micro); margin-bottom: 4px; }
.keys span::before { content: ""; display: inline-block; width: 14px; height: 2px; margin-right: 6px; vertical-align: middle; background: var(--off); }
.keys .on::before { background: var(--on); }
.log { margin-top: 14px; }
.log th:nth-child(2) { text-align: left; }
/* 窄的時候只在代號後面換行，不把名稱切成兩半 */
.log .who { text-align: left; white-space: normal; }
.log .nm { white-space: nowrap; }
.log .who a { margin-right: 6px; }
.log .off { color: var(--muted); }
.log .off.warn { color: var(--warn); }
.log td { vertical-align: top; }
.flag { white-space: nowrap; padding: 1px 6px; color: var(--warn); border-color: color-mix(in srgb, var(--warn) 55%, transparent); }
.late { display: block; color: var(--muted); font-size: var(--fs-micro); }
.more { margin-top: 10px; }
.cmp { margin-top: 22px; }
.cmp td:first-child { white-space: normal; }
@media (max-width: 429px) { .log th, .log td, .cmp th, .cmp td { padding-left: 3px; padding-right: 3px; } }
/* 很窄的手機：字小一級、名稱自己一行，放不下才斷，表格不會超出卡片 */
@media (max-width: 374px) { .log td { font-size: var(--fs-micro); } .log th, .log td { padding-left: 2px; padding-right: 2px; } .log .who a { display: block; margin-right: 0; } .log .nm { display: block; white-space: normal; } }
.how { margin-top: 16px; }
.how summary { font-weight: 600; }
.how ul { margin: 10px 0 0; padding-left: 20px; color: var(--muted); font-size: var(--fs-small); line-height: 1.6; }
</style>
