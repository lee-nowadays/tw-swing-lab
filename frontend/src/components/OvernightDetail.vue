<!-- 隔日沖的細節（隔日沖頁點一版打開的面板）：數字格、走勢、一天一列的紀錄、換個成本差多少、怎麼算的 -->
<template>
  <div>
    <template v-if="!row.waiting">
      <dl v-if="o.main.closed" class="nums">
        <div v-for="x in nums" :key="x.k"><dt>{{ x.k }}</dt><dd class="num" :class="x.c">{{ x.v }}</dd></div>
      </dl>

      <template v-if="series.length">
        <div class="keys"><span class="on">{{ row.name }}{{ row.return == null ? "" : ` ${pct(row.return, 2)}` }}</span><span v-if="versus.length" class="other">原版 {{ pct(vs.main_curve.at(-1)?.ret, 2) }}</span><span v-if="o.three" class="third">投票版 {{ pct(vs.vote_curve.at(-1)?.ret, 2) }}</span><span v-if="row.base != null">長期持有 0050 {{ pct(row.base, 2) }}</span></div>
        <LineBars :dates="chart.dates" :series="chart.series" :height="200" zero :join="chart.dates.length <= 5" :yfmt="axisPct" :tfmt="(v) => pct(v / 100, 2)" />
      </template>

      <table v-if="full.on && versus.length" class="cmp vs">
        <thead><tr><th>相同 {{ vs.days }} 個交易日</th><th>日均報酬率</th><th>報酬率</th><th>最大跌幅</th></tr></thead>
        <tbody>
          <tr v-for="x in versus" :key="x.id"><td>{{ x.name }}</td><td v-for="k in ['avg_day', 'return', 'max_drawdown']" :key="k" class="num" :class="sign(x[k], 2)">{{ pct(x[k], 2) }}</td></tr>
        </tbody>
      </table>

      <table v-if="days.length" class="log">
        <thead><tr><th>買進日</th><th>股票</th><th>買進價</th><th>賣出價</th><th>報酬率</th></tr></thead>
        <tbody>
          <template v-for="r in shown" :key="r.date">
          <tr :class="{ has: r.why }">
            <td class="num">{{ md(r.date) }}</td>
            <td v-if="r.stock_id" class="who"><RouterLink :to="`/stock/${r.stock_id}`">{{ r.stock_id }} <span class="nm">{{ r.name }}</span></RouterLink><span v-if="r.flag" class="chip flag">{{ r.flag }}</span></td>
            <template v-if="r.traded">
              <td class="num">{{ price(r.buy) }}</td>
              <td v-if="r.sell == null" colspan="2" class="off">尚未賣出</td>
              <template v-else>
                <td class="num">{{ price(r.sell) }}<span v-if="r.late" class="late">{{ md(r.sell_date) }} 賣出</span><span v-if="r.forced" class="late">以 9 折計價</span></td>
                <td class="num" :class="sign(r.net, 2)">{{ pct(r.net, 2) }}</td>
              </template>
            </template>
            <td v-else :colspan="r.stock_id ? 3 : 4" class="off" :class="{ warn: r.status === 'missed' }">{{ r.text }}</td>
          </tr>
          <!-- AI 版：那天寫的理由，點開看它還想過什麼、看了哪些新聞 -->
          <tr v-if="r.why" class="whyrow"><td colspan="5">
            <details v-if="r.ai" class="why">
              <summary>{{ r.why }}</summary>
              <ul>
                <li>{{ votesText(r) }}，{{ r.ai.saved_at }} 決定</li>
                <li v-if="r.ai.against">風險：{{ plainAi(r.ai.against) }}</li>
                <li v-for="x in r.ai.top3.filter((x) => x.stock_id !== r.stock_id)" :key="x.stock_id">其他候選 {{ x.stock_id }} {{ x.name }}：{{ plainAi(x.good) }}；{{ plainAi(x.bad) }}</li>
                <li v-for="(n, i) in r.ai.news" :key="i">{{ n.source }}：<a v-if="n.url" :href="n.url" target="_blank" rel="noopener noreferrer">{{ n.title }}</a><template v-else>{{ n.title }}</template></li>
              </ul>
            </details>
            <template v-else>{{ r.why }}</template>
          </td></tr>
          </template>
        </tbody>
      </table>
      <NButton v-if="days.length > shown.length" block secondary class="more" @click="limit += 30">查看更早的紀錄</NButton>

      <table v-if="full.on && compare.length > 1" class="cmp">
        <thead><tr><th>條件</th><th>平均報酬率</th><th>報酬率</th></tr></thead>
        <tbody>
          <tr v-for="x in compare" :key="x.id"><td>{{ x.name }}</td><td class="num" :class="sign(x.avg_net, 2)">{{ pct(x.avg_net, 2) }}</td><td class="num" :class="sign(x.return, 2)">{{ pct(x.return, 2) }}</td></tr>
        </tbody>
      </table>
    </template>

    <details class="how">
      <summary>{{ { [VOTE]: "投票版策略說明", [AI]: "AI 版策略說明" }[row.id] || "原版策略說明" }}</summary>
      <ul v-if="row.id === VOTE">
        <li v-if="versusText(o)">{{ versusText(o) }}</li>
        <li v-if="ended">{{ o.state_text }}</li>
        <li>這是模擬，不會真的下單。能不能賺錢、有沒有比原版好，都還沒驗證。</li>
        <li>和原版差在選股：取 8 個模型預估漲幅的平均，買進平均最高的 1 檔；平均沒超過 0.7% 就不進場。</li>
        <li>用的資料、買賣方式、交易成本、評估時間和提前停止的條件都和原版一樣。<template v-if="!row.waiting">到現在計算失敗 {{ o.main.missed ?? 0 }} 天，鎖漲停沒買到 {{ o.main.not_filled ?? 0 }} 次。</template></li>
        <li>只比較投票版開始後、兩版都有紀錄的交易日。<template v-if="o.versus">兩版都有買進的 {{ o.versus.both }} 天中，{{ o.versus.same }} 天買進同一檔。</template></li>
        <li>{{ o.versus?.judge_on && !versusText(o) ? `${shortDay(o.versus.judge_on, 0)} ` : "滿 12 個月" }}比較兩版績效，要累積 200 個交易日；不夠就延長，最長到開始後 18 個月。差距不夠大，就當作兩版差不多。</li>
        <li>之前用歷史資料試過 14 種改法，都沒有通過，這版最接近。用一樣的方式回測 2024 到 2026 年，兩版報酬差不多。</li>
      </ul>
      <ul v-else-if="row.id === AI">
        <li v-if="versusText(o)">{{ versusText(o) }}</li>
        <li v-if="ended">{{ o.state_text }}</li>
        <li>這是模擬，不會真的下單。能不能賺錢、有沒有比原版好，都還沒驗證。</li>
        <li>和原版差在選股：系統先選出 10 檔，AI 再看當天約 12:40 前的股價、大盤、類股和新聞標題，選 1 檔或不進場。</li>
        <li>AI 每天判斷 3 次，至少 2 次結果一樣才採用；3 次都不同就不進場。</li>
        <li>13:25 前決定，之後不再改。AI 沒有回應、新聞全部載入失敗或超過時間，當天不算，也不會事後補。<template v-if="!row.waiting">到現在計算失敗 {{ o.main.missed ?? 0 }} 天，鎖漲停沒買到 {{ o.main.not_filled ?? 0 }} 次。</template></li>
        <li>新聞來自 Yahoo 股市和中央社；個股當天沒有新聞時，AI 只看股價判斷。</li>
        <li>買賣方式、交易成本、評估時間和提前停止的條件都和原版一樣。</li>
        <li>只比較三版都有紀錄的交易日。<template v-if="o.three">AI 版和原版都有買進的 {{ o.three.both }} 天中，{{ o.three.same }} 天買進同一檔。</template></li>
        <li>{{ o.three?.judge_on && !versusText(o) ? `${shortDay(o.three.judge_on, 0)} ` : "滿 12 個月" }}比較 AI 版和原版的績效，要累積 200 個交易日；不夠就延長，最長到開始後 18 個月。</li>
        <li>換 AI 模型或提示詞的話，這份紀錄就停止，重新開始一份。</li>
      </ul>
      <ul v-else>
        <li v-if="ended">{{ o.state_text }}</li>
        <li>這是模擬，不會真的下單，能不能賺錢還沒驗證。</li>
        <li>每個交易日從成交金額達標的股票中，選出模型預估隔天開盤漲幅最高的 1 檔，收盤買進、隔天開盤賣出。預估漲幅都沒超過 0.7% 就不進場。</li>
        <li>只用當天 13:24 以前的股價預估，晚上計算，隔天開盤前存檔。計算失敗的那天不算，也不會事後補。<template v-if="!row.waiting">到現在計算失敗 {{ o.main.missed ?? 0 }} 天，鎖漲停沒買到 {{ o.main.not_filled ?? 0 }} 次。</template></li>
        <li>報酬率已扣除手續費（6 折）、證交稅和滑價，一買一賣合計 0.671%。</li>
        <li>開盤跌停賣不掉，改收盤賣；還是賣不掉就隔天再賣。暫停交易或下市滿 10 個交易日還賣不掉，用最後收盤價打 9 折計價。</li>
        <li>{{ judge }}評估結果，要完成 200 筆交易；不夠就延長，最長到開始後 18 個月。最大跌幅到 45%，或完成 100 筆後還是明顯虧損，就提前停止。</li>
        <li>就算通過評估，真的去買賣結果也可能不同：來不來得及算完、收盤買不買得到，都還沒驗證。</li>
      </ul>
    </details>
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, ref } from "vue";
import LineBars from "./market/LineBars.vue";
import { pct, price, sign } from "../api.js";
import { full } from "../full.js";
import { shortDay } from "../dates.js";
import { toLines } from "../paper.js";
import { AI, axisPct, compareRows, overnightDays, overnightSeries, plainAi, versusRows, versusText, VOTE, votesText } from "../overnight.js";

// o＝/api/overnight、/api/overnight-vote 或 /api/overnight-ai；row＝狀態卡的那一列（overnightRow）
const props = defineProps({ o: { type: Object, required: true }, row: { type: Object, required: true } });
const md = (s) => (s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : "—");
const nums = computed(() => {
  const m = props.o.main, up = (x) => ({ v: pct(x, 2), c: sign(x, 2) });
  return [
    { k: "勝率", v: m.win_rate == null ? "—" : `${(m.win_rate * 100).toFixed(1)}%` },
    { k: "平均獲利", ...up(m.avg_win) },
    { k: "平均虧損", ...up(m.avg_loss) },
    { k: "平均報酬率", ...up(m.avg_net) },
    { k: "最大跌幅", ...up(m.max_drawdown) },
    { k: "交易次數", v: `${m.closed ?? 0} 次` },
  ];
});
// 有結果了（過、沒過、已停、分不出來）：後端寫的那句放最前面
const ended = computed(() => !!props.o.state_text && !["waiting", "running"].includes(props.o.state));
const judge = computed(() => (props.o.judge_on && !ended.value ? `${shortDay(props.o.judge_on, 0)} ` : "開始滿 12 個月後"));
const series = computed(() => overnightSeries(props.o)), chart = computed(() => toLines(series.value));
const days = computed(() => overnightDays(props.o.rows, props.row.id === AI));
const limit = ref(10);
const shown = computed(() => days.value.slice(0, limit.value));
const compare = computed(() => compareRows(props.o));
const versus = computed(() => versusRows(props.o));
const vs = computed(() => props.o.versus || props.o.three);
</script>

<style scoped>
.nums { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px 8px; margin: 4px 0 18px; }
.nums dt { color: var(--muted); font-size: var(--fs-micro); }
.nums dd { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 600; }
.keys { display: flex; flex-wrap: wrap; gap: 2px 14px; font-size: var(--fs-micro); margin-bottom: 4px; }
.keys span::before { content: ""; display: inline-block; width: 14px; height: 2px; margin-right: 6px; vertical-align: middle; background: var(--off); }
.keys .on::before { background: var(--on); }
.keys .other::before { background: var(--warn); }
.keys .third::before { background: var(--third); }
.log { margin-top: 14px; }
.log th:nth-child(2) { text-align: left; }
/* 窄的時候只在代號後面換行，不把名稱切成兩半 */
.log .who { text-align: left; white-space: normal; }
.log .nm { white-space: nowrap; }
.log .who a { margin-right: 6px; }
.log .off { color: var(--muted); }
.log .off.warn { color: var(--warn); }
.log td { vertical-align: top; padding-top: 12px; padding-bottom: 12px; }
/* 股票連結的點按範圍是整列那麼高（44px），版面不變 */
.log .who a { position: relative; }
.log .who a::after { content: ""; position: absolute; inset: -14px -4px; }
.log .has td { border-bottom: 0; }
.log .whyrow td { text-align: left; white-space: normal; padding-top: 0; padding-bottom: 14px; color: var(--muted); font-size: var(--fs-small); line-height: 1.5; overflow-wrap: anywhere; }
.why summary { color: var(--text); padding-top: 6px; }
.why summary::after { inset: 0 0 -14px; } /* 不蓋到上面那檔股票的連結 */
.why ul { margin: 4px 0 6px; padding-left: 18px; }
.flag { white-space: nowrap; padding: 1px 6px; color: var(--warn); border-color: color-mix(in srgb, var(--warn) 55%, transparent); }
.late { display: block; color: var(--muted); font-size: var(--fs-micro); }
.more { margin-top: 10px; min-height: 44px; }
.cmp { margin-top: 22px; }
.cmp.vs { margin-top: 14px; }
.cmp td:first-child { white-space: normal; }
@media (max-width: 429px) { .log th, .log td, .cmp th, .cmp td { padding-left: 3px; padding-right: 3px; } }
/* 很窄的手機：字小一級、名稱自己一行，放不下才斷，表格不會超出卡片 */
@media (max-width: 374px) { .log td { font-size: var(--fs-micro); } .log th, .log td { padding-left: 2px; padding-right: 2px; } .log .who a { display: block; margin-right: 0; } .log .nm { display: block; white-space: normal; } }
.how { margin-top: 16px; }
.how summary { font-weight: 600; }
.how ul { margin: 10px 0 0; padding-left: 20px; color: var(--muted); font-size: var(--fs-small); line-height: 1.6; }
</style>
