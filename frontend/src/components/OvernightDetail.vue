<!-- 隔日沖的細節（模擬帳戶頁「看一個帳戶」裡面）：數字格、走勢、一天一列的紀錄、換個成本差多少、怎麼算的 -->
<template>
  <div>
    <template v-if="!row.waiting">
      <dl class="nums">
        <div v-for="x in nums" :key="x.k"><dt>{{ x.k }}</dt><dd class="num" :class="x.c">{{ x.v }}</dd></div>
      </dl>

      <template v-if="series.length">
        <div class="keys"><span class="on">{{ row.name }}</span><span v-if="series.length > 1">一直拿 0050</span></div>
        <LineChart :series="series" :height="200" money />
      </template>

      <table v-if="days.length" class="log">
        <thead><tr><th>日期</th><th>股票</th><th>買</th><th>賣</th><th>扣費後</th></tr></thead>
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
        <thead><tr><th>換個算法</th><th>每筆平均</th><th>報酬</th></tr></thead>
        <tbody>
          <tr v-for="x in compare" :key="x.id"><td>{{ x.name }}</td><td class="num" :class="sign(x.avg_net, 2)">{{ pct(x.avg_net, 2) }}</td><td class="num" :class="sign(x.return, 2)">{{ pct(x.return, 2) }}</td></tr>
        </tbody>
      </table>
    </template>

    <details class="how">
      <summary>怎麼算的</summary>
      <ul>
        <li v-if="ended">{{ o.state_text }}</li>
        <li>假錢，不會送出任何真的單。</li>
        <li>每個交易日晚上才算，只用當天 13:24 以前的股價和成交量，加上前一天以前的資料，猜每檔股票隔天開盤會漲多少。</li>
        <li>猜會漲超過 0.7% 的裡面，買最高的那 1 檔；都沒有超過就不買。平常成交不到 1 億元的、13:24 已經漲停的、隔天除權息的不挑。</li>
        <li>用當天收盤價買，下一個交易日開盤賣。收盤鎖漲停就是沒買到；開盤跌停賣不掉就改收盤賣，還是不行再等一天，賣掉前不買新的。停牌或下市，等 10 個交易日還賣不掉，照最後收盤價打 9 折算。</li>
        <li>每筆扣 0.671%：手續費 6 折、賣出的證交稅、買貴賣便宜各 0.1%。中間遇到除權息，股利加回來算。</li>
        <li>下一個交易日 09:00 前沒存好就是漏記，之後不補。<template v-if="!row.waiting">到現在漏記 {{ o.main.missed ?? 0 }} 天、鎖漲停沒買到 {{ o.main.not_filled ?? 0 }} 次。</template></li>
        <li>{{ judge }}才看有沒有過，賣完不到 200 筆就再等，最多等到 18 個月。要全部做到才算過：每筆平均有賺、不像只是運氣好、買賣價各再差 0.1% 還是賺、漏記不超過 5% 的交易日。</li>
        <li>從最高點跌 45%，或賣完 100 筆後明顯在賠，就提早停。</li>
        <li>過了也只代表可以開始談，不是建議投入。真的要買得在 13:24 當下算出來、收盤還要買得到，這兩件都還沒試過。</li>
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
    { k: "最多跌過", v: m.max_drawdown == null ? "—" : `${(Math.abs(m.max_drawdown) * 100).toFixed(1)}%` },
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
