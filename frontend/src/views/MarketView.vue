<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">讀不到市場資料：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk" :class="{ 'show-why': explain.on }">
    <!-- 分頁列放最上面（跟「我的」一樣）：只有總覽有大標題那句話和今天卡，換分頁時這一排才不會跳 -->
    <TabBar :value="tab" :tabs="tabs" aria-label="儀表板分頁" @update:value="go" />
    <header class="head">
      <h1 :class="{ hide: tab !== 'ov' }">{{ tab === "ov" ? (full.on ? headline : headline.split("，")[0]) : tabs.find((t) => t[0] === tab)[1] }}</h1>
      <p class="muted">{{ md(D.date) }} 收盤
        <template v-if="full.on && D.us">・美股 {{ D.us.date }} 收盤</template></p>
      <NButton v-if="full.on" text type="primary" class="whybtn" @click="explain.on = !explain.on">{{ explain.on ? "收起" : "看更多數字" }}</NButton>
    </header>
    <StaleNote :date="D.date" what="市場資料" />
    <!-- 今天卡（審查 M1）：今天有沒有要你看的事，點了到「今天要做的事」。網站不對你的真錢出買賣建議，這裡不會有買賣。 -->
    <template v-if="tab === 'ov'">
      <RouterLink v-if="todo?.count" to="/today" class="card todaycard has">
        <strong>{{ todo.headline }}</strong>
        <span v-for="x in todo.items" :key="x.key" class="todo-item">・{{ x.text }}</span>
        <span class="muted">看今天 →</span>
      </RouterLink>
    </template>

    <!-- 總覽 -->
    <section v-if="tab === 'ov'">
      <div class="tiles">
        <div class="tile"><div class="k">加權指數</div><div class="v" :class="cls(tchg)">{{ N(tx.at(-1), 0) }}</div>
          <div class="d"><span :class="cls(tchg)">{{ S(tchg, 2) }}%</span>・<span class="keep">離 {{ md(D.dates[hiIdx]) }} 高點 {{ S(fromHi, 1) }}%</span></div></div>
        <div class="tile"><div class="k">普通股成交值（億元）</div><div class="v">{{ N(last(D.turnover.total), 0) }}</div>
          <div class="d">平常的 {{ N(last(D.turnover.vs20), 2) }} 倍<template v-if="last(D.turnover.tsmc_share) != null">・台積電占 {{ N(last(D.turnover.tsmc_share), 1) }}%</template></div></div>
        <div class="tile three">
          <div v-for="[n, k] in flowOpts" :key="k"><div class="k">{{ n }}（億）</div><div class="v" :class="cls(F[k].at(-1))">{{ S(F[k].at(-1), 1) }}</div></div>
          <div v-if="F.foreign.at(-1) == null" class="d">{{ md(D.date) }} 的還沒收齊</div></div>
        <div class="tile more"><div class="k">上漲 / 下跌家數</div>
          <div class="v"><span class="pos">{{ N(B.adv.at(-1), 0) }}</span> / <span class="neg">{{ N(B.dec.at(-1), 0) }}</span></div>
          <div class="d">上漲成交量占 {{ N(last(B.up_volume_pct), 0) }}%・漲停 {{ N(B.limit_up.at(-1), 0) }} 家</div></div>
        <div class="tile more"><div class="k">52 週新高 − 新低</div><div class="v" :class="cls(netHL)">{{ S(netHL, 0) }}</div>
          <div class="d">新高 {{ B.new_high.at(-1) }}、新低 {{ B.new_low.at(-1) }}・5 天前新低 {{ B.new_low.at(-6) }}</div></div>
        <div class="tile more"><div class="k">站上 50 日線</div><div class="v">{{ N(last(B.above50), 0) }}%</div>
          <div class="d">200 日線 {{ N(last(B.above200), 0) }}%・20 日線 {{ N(last(B.above20), 0) }}%</div></div>
      </div>
      <div class="card"><h3>大盤和一般股票誰漲得多</h3>
        <template v-if="EV">
          <NTabs v-model:value="evDays" type="segment" size="small" class="opts">
            <NTab v-for="o in evOpts" :key="o[0]" :name="o[0]">{{ o[1] }}</NTab>
          </NTabs>
          <p class="why">一般股票＝{{ md(EV.start) }} 那天就已上市、之前 20 天日均成交值 {{ N(D.eq_vs_index.min_turnover / 1e4, 0) }} 萬以上的 {{ N(EV.n, 0) }} 檔普通股，每檔各自從那天抱到現在的報酬取中位數；等權平均＝每檔放一樣多的錢。一般股票的線比加權低很多，代表指數是少數大型股撐起來的；兩條線差不多，就是大家一起漲跌。{{ md(EV.start) }}＝100。</p>
          <Legend :items="[['加權指數', 'var(--c1)'], ['一般股票', 'var(--c2)'], ...(explain.on ? [['等權平均', 'var(--c5)', true]] : [])]" />
          <LineBars :dates="EV.dates" :height="260" :refs="[100]" :tfmt="(v) => `${N(v - 100, 1)}%`"
            :series="[{ n: '加權指數', c: 'var(--c1)', v: EV.taiex }, { n: '一般股票', c: 'var(--c2)', v: EV.median }, ...(explain.on ? [{ n: '等權平均', c: 'var(--c5)', v: EV.mean, sw: 1.5, dash: '4 3' }] : [])]" />
          <p class="muted small">{{ evOpts.find((o) => o[0] === evDays)[1] }}：加權 <span :class="cls(last(EV.taiex) - 100)">{{ S(last(EV.taiex) - 100, 1) }}%</span>、一般股票 <span :class="cls(last(EV.median) - 100)">{{ S(last(EV.median) - 100, 1) }}%</span><template v-if="explain.on">、等權平均 <span :class="cls(last(EV.mean) - 100)">{{ S(last(EV.mean) - 100, 1) }}%</span></template></p>
        </template>
        <template v-else>
          <p class="why">一般股票的線換了算法（原本的算法會把一般股票算得太差），下一次每天更新後才會出現。一年前＝100。</p>
          <LineBars :dates="D.dates" :height="260" :refs="[100]" :series="[{ n: '加權指數', c: 'var(--c1)', v: D.taiex_index }]"
            :extra="(i) => `加權指數點位 ${N(tx[i], 0)}`" />
        </template></div>
      <div v-if="full.on" class="grid2">
        <div class="card"><h3>站上均線的股票比例</h3>
          <p class="why">50 日線比例跌破 20% 通常是殺過頭，回到 50% 以上才算多數股票轉強。</p>
          <Legend :items="[['20 日', 'var(--c1)'], ['50 日', 'var(--c2)'], ['200 日', 'var(--c5)']]" />
          <LineBars :dates="D.dates" :lo="0" :hi="100" :yfmt="pctAxis" :tfmt="pct0"
            :series="[{ n: '站上 20 日', c: 'var(--c1)', v: B.above20, sw: 1.5 }, { n: '站上 50 日', c: 'var(--c2)', v: B.above50 }, { n: '站上 200 日', c: 'var(--c5)', v: B.above200 }]" /></div>
        <div class="card"><h3>各類股有幾 % 的股票站上 50 日線</h3>
          <p class="why">近 {{ D.sector_heat.dates.length }} 天，成交比重前 14 個類股。</p>
          <HeatMap :dates="D.sector_heat.dates" :rows="D.sector_heat.rows" :order="sectorOrder" :limit="14" /></div>
      </div>
    </section>

    <!-- 市場寬度 -->
    <section v-if="tab === 'br'">
      <div class="grid2">
        <div class="card"><h3>騰落線</h3><p class="why">上漲家數減下跌家數的累計。指數創高、騰落線不創高，就是少數股票在撐盤。</p>
          <LineBars :dates="D.dates" :series="[{ n: '騰落線', c: 'var(--c1)', v: B.ad_line }]" :tfmt="(v) => N(v, 0)"
            :extra="(i) => `當天上漲 ${B.adv[i]}、下跌 ${B.dec[i]}`" /></div>
        <div class="card"><h3>52 週新高、新低家數</h3><p class="why">新低家數暴增常是恐慌點；新高家數回來才代表有新主流。</p>
          <Legend :items="[['新高', 'var(--up)'], ['新低', 'var(--down)']]" />
          <LineBars :dates="D.dates" zero :yfmt="absAxis" :tfmt="(v) => `${N(Math.abs(v), 0)} 家`"
            :series="[{ n: '新高', type: 'bar', c: 'var(--up)', v: B.new_high }, { n: '新低', type: 'bar', c: 'var(--down)', v: neg(B.new_low) }]" /></div>
        <div class="card"><h3>McClellan 擺盪指標</h3><p class="why">漲跌家數的短中期動能差，正值代表寬度在轉強。</p>
          <LineBars :dates="D.dates" zero :series="[{ n: 'McClellan', type: 'bar', c: upDown, v: B.mcclellan }]" /></div>
        <div class="card"><h3>上漲成交量占比</h3><p class="why">超過 90% 是「全面買盤」日，連續出現常在底部。</p>
          <LineBars :dates="D.dates" :lo="0" :hi="100" :refs="[90, 10]" :yfmt="pctAxis" :tfmt="pct0"
            :series="[{ n: '上漲成交量占比', type: 'bar', c: 'var(--c1)', v: B.up_volume_pct }]" /></div>
        <div class="card"><h3>漲停、跌停家數</h3><p class="why">投機熱度。漲停家數暴增常在反彈第一天。</p>
          <Legend :items="[['漲停', 'var(--up)'], ['跌停', 'var(--down)']]" />
          <LineBars :dates="D.dates" zero :yfmt="absAxis" :tfmt="(v) => `${N(Math.abs(v), 0)} 家`"
            :series="[{ n: '漲停', type: 'bar', c: 'var(--up)', v: B.limit_up }, { n: '跌停', type: 'bar', c: 'var(--down)', v: neg(B.limit_down) }]" /></div>
        <div class="card"><h3>波動度</h3><p class="why">20 日年化實現波動度。台灣沒有現成的 VIX，這是最接近的恐慌溫度計。</p>
          <Legend :items="[['加權指數', 'var(--c1)'], ['個股中位數', 'var(--c2)']]" />
          <LineBars :dates="D.dates" :yfmt="pctAxis" :tfmt="pct0"
            :series="[{ n: '加權指數', c: 'var(--c1)', v: D.vol.taiex_20d }, { n: '個股中位數', c: 'var(--c2)', v: D.vol.median_stock_20d }]" /></div>
      </div>
      <div class="card"><h3>大盤強弱的四個分項</h3>
        <Legend :items="[['趨勢', 'var(--c1)'], ['寬度', 'var(--c2)'], ['強勢股比例', 'var(--c3)'], ['寬度動能', 'var(--c5)']]" />
        <LineBars :dates="D.dates" :lo="0" :hi="100" :extra="(i) => `綜合分數 ${N(D.regime.score[i], 1)}`"
          :series="[{ n: '趨勢', c: 'var(--c1)', v: D.regime.trend }, { n: '寬度', c: 'var(--c2)', v: D.regime.breadth }, { n: '強勢股比例', c: 'var(--c3)', v: D.regime.uptrend }, { n: '寬度動能', c: 'var(--c5)', v: D.regime.breadth_momentum, sw: 1.5 }]" /></div>
    </section>

    <!-- 類股 -->
    <section v-if="tab === 'sec'">
      <div v-if="full.on && D.indices && D.indices.length" class="card"><h3>證交所類股指數</h3>
        <p class="why">官方類股指數（上市）。5 日、20 日要等資料存滿才有。</p>
        <SortTable :cols="idxCols" :rows="D.indices" :sort="2" :limit="12" unit="類" /></div>
      <div class="card"><h3>資金集中在哪些類股</h3>
        <p class="why">報酬左邊是成交值加權，右邊是類股內個股的中位數；差很多代表被少數大型股帶著走。成交比重「是平常幾倍」（跟近 20 日比）大於 1 是資金正在流進來。點欄位名稱排序。</p>
        <SortTable :cols="secCols" :rows="D.sectors" :sort="1" :limit="12" unit="類" remember="tw-sectors" /></div>
      <div v-if="full.on" class="card"><h3>各類股有幾 % 的股票站上 50 日線</h3>
        <HeatMap :dates="D.sector_heat.dates" :rows="D.sector_heat.rows" :order="sectorOrder" /></div>
    </section>

    <!-- 三大法人 -->
    <section v-if="tab === 'fl'">
      <p v-if="fullIdx > 0" class="stale-line">三大法人 {{ F.full_since }} 起才有全部股票（{{ N(fullCoverage(F.coverage, fullIdx), 0) }} 檔），之前只有約 {{ N(F.coverage[fullIdx - 1], 0) }} 檔，灰底那段不能拿來比。</p>
      <p v-if="flowGapText(D.dates, F.foreign)" class="stale-line">{{ flowGapText(D.dates, F.foreign) }}</p>
      <div class="tiles">
        <div class="tile"><div class="k">外資 {{ md(D.date) }}</div><div class="v" :class="cls(F.foreign.at(-1))">{{ S(F.foreign.at(-1), 1) }} 億</div>
          <div class="d more">占成交值 {{ S(F.foreign_pct_turnover.at(-1), 2) }}%</div></div>
        <div class="tile"><div class="k">外資 近 5 日</div><div class="v" :class="cls(sum5(F.foreign))">{{ S(sum5(F.foreign), 0) }} 億</div></div>
        <div class="tile"><div class="k">投信 {{ md(D.date) }}</div><div class="v" :class="cls(F.trust.at(-1))">{{ S(F.trust.at(-1), 1) }} 億</div></div>
        <div class="tile"><div class="k">自營商 {{ md(D.date) }}</div><div class="v" :class="cls(F.dealer.at(-1))">{{ S(F.dealer.at(-1), 1) }} 億</div></div>
      </div>
      <div class="card"><h3>每日買賣超（億元）</h3>
        <NTabs v-model:value="flow" type="segment" size="small" class="opts">
          <NTab v-for="o in flowOpts" :key="o[1]" :name="o[1]">{{ o[0] }}</NTab>
        </NTabs>
        <LineBars :dates="D.dates" zero :shade-to="fullIdx" :tfmt="(v) => `${S(v, 1)} 億`"
          :extra="(i) => `涵蓋 ${N(F.coverage[i], 0)} 檔`"
          :series="[{ n: flowOpts.find((o) => o[1] === flow)[0], type: 'bar', c: upDown, v: F[flow] }]" /></div>
      <div class="grid2">
        <div class="card"><h3>外資近 5 日買超前 10（億元）</h3><SortTable :cols="flowCols" :rows="F.top_foreign_buy_5d" /></div>
        <div class="card"><h3>外資近 5 日賣超前 10（億元）</h3><SortTable :cols="flowCols" :rows="F.top_foreign_sell_5d" /></div>
        <div v-if="full.on" class="card"><h3>投信連續買超</h3><p class="why">台股最常被追蹤的籌碼訊號，常和新基金建倉、季底作帳有關。</p>
          <SortTable :cols="streakCols" :rows="F.trust_streaks" :sort="2" /></div>
        <div class="card"><h3>投信近 5 日買超前 10（億元）</h3><SortTable :cols="flowCols" :rows="F.top_trust_buy_5d" /></div>
      </div>
      <div v-if="full.on" class="card"><h3>法人買賣超依類股（億元）</h3><SortTable :cols="flIndCols" :rows="flInd" :sort="1" :limit="12" unit="類" /></div>
    </section>

    <!-- 籌碼：期貨、選擇權、融資、借券 -->
    <section v-if="tab === 'ch'">
      <div v-if="!C" class="card">期貨、選擇權、融資和借券的資料還沒進來，晚上抓完就會出現。</div>
      <template v-else>
        <p class="muted small">期貨選擇權 {{ md(C.dates.at(-1)) }}・融資借券 {{ C.credit_date ? md(C.credit_date) : "—" }}
          <template v-if="futDays < CHART_DAYS || creditRun < 21">・資料是最近才開始存的：期貨選擇權有 {{ futDays }} 天、融資借券連續 {{ creditRun }} 天，不夠的地方會寫「資料累積中」。</template></p>
        <div class="tiles">
          <div class="tile"><div class="k">外資台指期淨未平倉</div>
            <div class="v" :class="cls(last(C.fut_f))">{{ S(last(C.fut_f), 0) }} 口</div>
            <div class="d">比前一天 <span :class="cls(dlt(C.fut_f, 1))">{{ S(dlt(C.fut_f, 1), 0) }}</span>・約 {{ S(last(C.fut_f_amt), 0) }} 億</div>
            <div v-if="dlt(C.fut_f, 1) == null" class="d">{{ accum(C.fut_f, 2) || "前一個交易日沒資料" }}</div></div>
          <div class="tile"><div class="k">投信台指期淨未平倉</div>
            <div class="v" :class="cls(last(C.fut_t))">{{ S(last(C.fut_t), 0) }} 口</div>
            <div class="d">比前一天 <span :class="cls(dlt(C.fut_t, 1))">{{ S(dlt(C.fut_t, 1), 0) }}</span>・自營商 <span :class="cls(last(C.fut_d))">{{ S(last(C.fut_d), 0) }}</span> 口</div></div>
          <div class="tile"><div class="k">外資選擇權 買權／賣權（億，正＝買方）</div>
            <div class="v"><span :class="cls(last(C.opt_f_call))">{{ S(last(C.opt_f_call), 1) }}</span> / <span :class="cls(last(C.opt_f_put))">{{ S(last(C.opt_f_put), 1) }}</span></div></div>
          <div class="tile"><div class="k">買賣權未平倉比（P/C）</div>
            <div class="v">{{ N(last(C.pcr_oi), 0) }}%</div>
            <div class="d">20 天前 {{ ago(C.pcr_oi, 20) == null ? accum(C.pcr_oi, 21) || "—" : `${N(ago(C.pcr_oi, 20), 0)}%` }}・成交量比 {{ N(last(C.pcr_vol), 0) }}%</div></div>
          <div class="tile"><div class="k">上市融資餘額（億）</div>
            <div class="v">{{ N(last(C.margin_amt), 0) }}</div>
            <div class="d">5 天 <span :class="cls(dlt(C.margin_amt, 5))">{{ S(dlt(C.margin_amt, 5), 0) }}</span> 億・20 天 <span :class="cls(dlt(C.margin_amt, 20))">{{ S(dlt(C.margin_amt, 20), 0) }}</span> 億</div>
            <div v-if="dlt(C.margin_amt, 20) == null" class="d">20 天變化：{{ accum(C.margin_amt, 21) || "那天沒資料" }}</div></div>
          <div v-if="C.sbl_total" class="tile"><div class="k">借券賣出餘額（萬張）<template v-if="C.sbl_total.date && C.sbl_total.date !== C.credit_date">・{{ C.sbl_total.date.slice(5) }} 的</template></div>
            <div class="v">{{ N(last(C.sbl_total.v), 0) }}</div>
            <div class="d">5 天 {{ S(dlt(C.sbl_total.v, 5), 1) }}・20 天 {{ S(dlt(C.sbl_total.v, 20), 1) }} 萬張</div>
            <div v-if="dlt(C.sbl_total.v, 20) == null" class="d">20 天變化：{{ accum(C.sbl_total.v, 21) || "那天沒資料" }}</div></div>
        </div>
        <div class="grid2">
          <div class="card"><h3>外資台指期淨未平倉（口）</h3>
            <p class="why">負數是淨空單。外資現貨買、期貨空單也加大，多半是避險；現貨賣、期貨空單一起加大，才是真的看壞。</p>
            <Few :dates="C.dates" :values="[C.fut_f]" :names="['外資']" :fmt="(v) => `${S(v, 0)} 口`" :need="CHART_DAYS">
            <LineBars :dates="C.dates" zero :tfmt="(v) => `${S(v, 0)} 口`" :extra="(i) => `加權指數 ${N(C.taiex && C.taiex[i], 0)}`"
              :series="[{ n: '外資', type: 'bar', c: upDown, v: C.fut_f }]" /></Few></div>
          <div class="card"><h3>投信、自營商台指期淨未平倉（口）</h3>
            <p class="why">投信的期貨多半是基金避險；自營商部位小、方向變得快，常跟著當天盤勢。</p>
            <Legend :items="[['投信', 'var(--c1)'], ['自營商', 'var(--c2)']]" />
            <Few :dates="C.dates" :values="[C.fut_t, C.fut_d]" :names="['投信', '自營商']" :fmt="(v) => `${S(v, 0)} 口`" :need="CHART_DAYS">
            <LineBars :dates="C.dates" zero :tfmt="(v) => `${S(v, 0)} 口`"
              :series="[{ n: '投信', c: 'var(--c1)', v: C.fut_t }, { n: '自營商', c: 'var(--c2)', v: C.fut_d }]" /></Few></div>
          <div class="card"><h3>外資台指選擇權淨未平倉（億元）</h3>
            <p class="why">買權淨買、賣權淨賣偏多；賣權淨買（買保險）變大，代表外資在防下跌。</p>
            <Legend :items="[['買權', 'var(--up)'], ['賣權', 'var(--down)']]" />
            <Few :dates="C.dates" :values="[C.opt_f_call, C.opt_f_put]" :names="['買權', '賣權']" :fmt="(v) => `${S(v, 1)} 億`" :need="CHART_DAYS">
            <LineBars :dates="C.dates" zero :tfmt="(v) => `${S(v, 1)} 億`"
              :series="[{ n: '買權', c: 'var(--up)', v: C.opt_f_call }, { n: '賣權', c: 'var(--down)', v: C.opt_f_put }]" /></Few></div>
          <div class="card"><h3>買賣權未平倉比（%）</h3>
            <p v-if="pcr.dates.length < 40" class="why">期交所只給最近一個月，之後每天累積。結算日（每月第三個週三）未平倉會掉，比值常跳一下。</p>
            <p class="why">全市場賣權未平倉 ÷ 買權未平倉。台股習慣看成「賣權賣方多＝支撐強」，比值高偏多、急降偏空；要看變化，不看絕對值。</p>
            <Few :dates="pcr.dates" :values="[pcr.v]" :names="['未平倉比']" :fmt="(v) => `${N(v, 1)}%`" :need="CHART_DAYS">
            <LineBars :dates="pcr.dates" :refs="[100]" :tfmt="(v) => `${N(v, 1)}%`"
              :series="[{ n: '未平倉比', c: 'var(--c1)', v: pcr.v }]" /></Few></div>
          <div class="card"><h3>上市融資餘額（億元）</h3>
            <p class="why">融資是散戶的槓桿。指數漲、融資跟著大增是散戶追高；指數跌、融資大減是斷頭，籌碼反而變乾淨。</p>
            <Few :dates="C.dates" :values="[C.margin_amt]" :names="['融資餘額']" :fmt="(v) => `${N(v, 1)} 億`" :need="CHART_DAYS">
            <LineBars :dates="C.dates" :tfmt="(v) => `${N(v, 1)} 億`" :extra="(i) => `加權指數 ${N(C.taiex && C.taiex[i], 0)}`"
              :series="[{ n: '融資餘額', c: 'var(--c1)', v: C.margin_amt }]" /></Few></div>
          <div v-if="C.sbl_total" class="card"><h3>借券賣出餘額（萬張，上市櫃合計）</h3>
            <p class="why">借券賣出多是法人放空或避險。總量持續增加代表法人看壞的部位在累積；大幅回補常伴隨反彈。</p>
            <Few :dates="C.sbl_total.dates" :values="[C.sbl_total.v]" :names="['借券賣出餘額']" :fmt="(v) => `${N(v, 1)} 萬張`" :need="CHART_DAYS">
            <LineBars :dates="C.sbl_total.dates" :tfmt="(v) => `${N(v, 1)} 萬張`"
              :series="[{ n: '借券賣出餘額', c: 'var(--c5)', v: C.sbl_total.v }]" /></Few></div>
        </div>
        <div class="grid2">
          <div class="card"><h3>借券賣出 5 日增加最多（億元）</h3>
            <p class="why">法人在放空的股票。股價沒跌、空單卻一直加，要小心。</p>
            <p v-if="creditRun < 6" class="muted">5 日變化{{ accumText(creditRun, 6) }}。</p>
            <SortTable v-else :cols="sblCols" :rows="C.sbl_up || []" /></div>
          <div class="card"><h3>借券賣出 5 日減少最多（億元）</h3>
            <p class="why">法人在回補空單的股票，常是看法轉變的訊號。</p>
            <p v-if="creditRun < 6" class="muted">5 日變化{{ accumText(creditRun, 6) }}。</p>
            <SortTable v-else :cols="sblCols" :rows="C.sbl_down || []" /></div>
          <div class="card"><h3>融資 5 日增加最多（億元）</h3>
            <p class="why">散戶在加碼的股票。股價不漲、融資一直增加，是籌碼變亂的警訊。</p>
            <p v-if="creditRun < 6" class="muted">5 日變化{{ accumText(creditRun, 6) }}。</p>
            <SortTable v-else :cols="mgCols" :rows="C.margin_up || []" /></div>
          <div class="card"><h3>融資 5 日減少最多（億元）</h3>
            <p class="why">融資退場的股票。股價撐住、融資大減，代表浮額被洗掉。</p>
            <p v-if="creditRun < 6" class="muted">5 日變化{{ accumText(creditRun, 6) }}。</p>
            <SortTable v-else :cols="mgCols" :rows="C.margin_down || []" /></div>
        </div>
      </template>
    </section>

    <!-- 異常個股 -->
    <section v-if="tab === 'mv'">
      <div class="grid2">
        <div v-if="full.on" class="card"><h3>爆量股</h3><p class="why">成交值是平常的幾倍。沒有新聞的爆量常是消息先走或主力進場。</p>
          <SortTable :cols="[...mvBase, { h: '是平常幾倍', g: (x) => x.spike, f: (v) => `${N(v, 1)}×` }, { h: '5 日\n漲跌 %', g: (x) => x.ret5, f: (v) => S(v, 1), c: cls }]" :rows="M.spikes" :sort="4" /></div>
        <div class="card"><h3>成交值前 15</h3><p class="why">市場的錢今天在哪裡。</p>
          <SortTable :cols="[...mvBase, toCol]" :rows="M.turnover_top" :sort="4" /></div>
        <div class="card"><h3>個股漲幅前 10（日均 5,000 萬以上）</h3><SortTable :cols="[...mvBase, toCol]" :rows="M.up" /></div>
        <div class="card"><h3>個股跌幅前 10（日均 5,000 萬以上）</h3><SortTable :cols="[...mvBase, toCol]" :rows="M.down" /></div>
      </div>
      <div v-if="full.on" class="card"><h3>強勢股：近半年漲最多、成交量夠的股票</h3>
        <p class="why">共 {{ D.leaders.n }} 檔，{{ N(D.leaders.above50, 0) }}% 還站在 50 日線上。產業分布：{{ leaderMix }}。強勢股集中的產業就是這一輪的主流。</p>
        <SortTable :cols="[...mvBase, { h: '近半年 %', g: (x) => x.mom, f: (v) => S(v, 0), c: cls }, { h: '5 日\n漲跌 %', g: (x) => x.ret5, f: (v) => S(v, 1), c: cls }]" :rows="D.leaders.top" :sort="4" :limit="12" /></div>
    </section>

    <!-- 月營收 -->
    <section v-if="tab === 'rev'">
      <template v-if="R">
        <p v-if="revCov" :class="revenueNote(revCov) ? 'banner' : 'muted small'">{{ revenueText(revCov) }}<template v-if="R.pending">。{{ revenueSettled(R) }}</template><template v-else-if="revenueNote(revCov)">{{ revCov.complete === false ? "（還差的公司陸續公布、網站每天補抓）" : "" }}，下面的家數比例先別當真。</template></p>
        <div class="tiles">
          <div class="tile"><div class="k">年增為正的公司</div><div class="v">{{ N(R.pos_yoy_pct, 0) }}%</div><div class="d">{{ ym(R.latest_month) }}・{{ N(R.with_yoy, 0) }} 家有去年同期</div></div>
          <div class="tile"><div class="k">年增率中位數</div><div class="v" :class="cls(R.median_yoy)">{{ S(R.median_yoy, 1) }}%</div></div>
          <div class="tile"><div class="k">創 12 個月新高</div><div class="v">{{ N(R.high12_count, 0) }} 家</div></div>
          <div v-if="R.tsmc && R.tsmc[0]" class="tile"><div class="k">台積電{{ R.tsmc_month ? `（${R.tsmc_month % 100} 月）` : "" }}</div><div class="v">{{ N(R.tsmc[0].rev, 0) }} 億</div>
            <div class="d">年增 <span :class="cls(R.tsmc[0].yoy)">{{ S(R.tsmc[0].yoy, 1) }}%</span>、月增 <span :class="cls(R.tsmc[0].mom)">{{ S(R.tsmc[0].mom, 1) }}%</span></div></div>
          <div class="tile"><div class="k">半導體（不含台積電）年增</div><div class="v" :class="cls(R.semi_ex_tsmc_yoy)">{{ S(R.semi_ex_tsmc_yoy, 1) }}%</div></div>
        </div>
        <div class="grid2">
          <div class="card"><h3>各產業營收年增</h3><p class="why">年增為正的公司比例，看得出景氣是全面還是只有少數公司。</p>
            <SortTable :cols="revIndCols" :rows="R.by_ind" :sort="2" :limit="12" unit="類" /></div>
          <div class="card"><h3>營收創 12 個月新高</h3><p class="why">右欄是股價近 20 日表現，看市場反應了沒。已排除去年同月營收太小的公司。</p>
            <SortTable :cols="revCols" :rows="R.highs" :sort="3" :limit="12" /></div>
        </div>
        <div class="card"><h3>營收加速最多</h3><p class="why">近一個月年增減掉前三個月平均年增。已排除去年同月營收太小、年增動輒幾千 % 的公司。</p>
          <SortTable :cols="revAccCols" :rows="R.accel_top" :sort="5" :limit="12" /></div>
      </template>
      <p v-else class="card muted">還沒有月營收資料。</p>
    </section>

    <!-- 美股 -->
    <section v-if="tab === 'us'">
      <template v-if="U">
        <div class="tiles">
          <div class="tile"><div class="k">QQQ 前一晚</div><div class="v" :class="cls(U.QQQ.ret1)">{{ S(U.QQQ.ret1, 2) }}%</div><div class="d">距 200 日線 {{ S(U.QQQ.dist200, 1) }}%</div></div>
          <div class="tile"><div class="k">SPY 前一晚</div><div class="v" :class="cls(U.SPY.ret1)">{{ S(U.SPY.ret1, 2) }}%</div><div class="d">距 200 日線 {{ S(U.SPY.dist200, 1) }}%</div></div>
          <div class="tile"><div class="k">QQQ 從高點</div><div class="v">{{ S(last(U.QQQ.dd), 1) }}%</div><div class="d">20 日波動 {{ N(U.QQQ.vol20, 0) }}%</div></div>
          <div class="tile"><div class="k">QQQ 相對 SPY（50 日）</div><div class="v" :class="cls(U.qqq_spy_50d)">{{ S(U.qqq_spy_50d, 1) }}%</div><div class="d">負值＝科技股落後</div></div>
        </div>
        <div class="grid2">
          <div class="card"><h3>QQQ 與 200 日線</h3><p class="why">美股科技股的大方向，台股電子股的天花板。</p>
            <Legend :items="[['QQQ', 'var(--c1)'], ['200 日線', 'var(--muted)']]" />
            <LineBars :dates="U.dates" :series="[{ n: 'QQQ', c: 'var(--c1)', v: U.QQQ.close }, { n: '200 日線', c: 'var(--muted)', v: U.QQQ.ma200, sw: 1.5 }]" /></div>
          <div class="card"><h3>從高點回落</h3>
            <Legend :items="[['QQQ', 'var(--c1)'], ['SPY', 'var(--c2)']]" />
            <LineBars :dates="U.dates" :hi="0" :yfmt="pctAxis" :tfmt="(v) => `${N(v, 1)}%`"
              :series="[{ n: 'QQQ', c: 'var(--c1)', v: U.QQQ.dd }, { n: 'SPY', c: 'var(--c2)', v: U.SPY.dd }]" /></div>
          <div class="card"><h3>QQQ / SPY 相對強弱</h3><p class="why">往上是科技股領漲，往下是資金轉往其他產業。一年前＝100。</p>
            <LineBars :dates="U.dates" :refs="[100]" :series="[{ n: 'QQQ / SPY', c: 'var(--c1)', v: U.qqq_spy }]" /></div>
          <div class="card"><h3>美股前一晚 vs 台股隔天</h3>
            <p class="why">過去 {{ O.n }} 天，QQQ 前一晚漲 1%，台股隔天收盤平均跟 {{ N(O.beta_cc, 2) }}%、開盤跟 {{ N(O.beta_gap, 2) }}%（相關係數 {{ N(O.corr_cc, 2) }}）。黃點是最近一天。</p>
            <Scatter :points="O.scatter" :beta="O.beta_cc" /></div>
        </div>
      </template>
      <p v-else class="card muted">還沒有美股資料。</p>
    </section>

    <!-- 說明 -->
    <section v-if="tab === 'about'">
      <div class="card"><h3>這頁的資料</h3>
        <ul class="list">
          <li>全部從網站每天收盤後抓的資料算：上市櫃全部股票的價量（還原除權息）、三大法人、月營收、證交所類股指數、美股 QQQ 和 SPY。</li>
          <li>籌碼分頁：期交所的台指期、台指選擇權三大法人未平倉和買賣權比，證交所、櫃買中心的融資融券和借券賣出餘額。融資金額只有上市；借券、融資個股是上市櫃都有。</li>
          <li>寬度、類股、異常股只算普通股；流動性門檻是近 20 日平均成交值 5,000 萬以上。</li>
          <li>類股、同業、營收依產業用的是證交所、櫃買中心公開的公司基本資料裡的產業別（例如廣達是電腦及週邊設備業、欣興是電子零組件業）；公開資料裡沒有的才用原本的產業別，沒有產業別的歸在「未分類」。只影響顯示，哪些算普通股不受影響。</li>
          <li>成交值、寬度、新高新低都只算普通股（不含 ETF）。52 週新高＝上市滿 250 個交易日、收盤（還原）創近 250 天新高，和選股表「離一年高點」同一個算法。</li>
          <li>「加權指數 vs 一般股票」：基期那天已上市、之前 20 天日均成交值 2,000 萬以上的普通股，每檔各自抱到今天的報酬取中位數；之後才上市的不算，中途下市的停在最後一天。</li>
          <li>三大法人從 2026-12-17 起才是全市場；月營收每月 10 日前後陸續公布，網站每天補抓，過了 10 日收到的家數還不到上市櫃普通股的 95% 會標「還沒收齊」。公布期間，比例和名單先整份用上個月的；選股、個股、持股分析裡還沒公布的公司先列上個月的，數字旁邊寫月份。</li>
          <li>這頁的數字算好時間：{{ twTime(D.computed_at) }}。</li>
        </ul></div>
    </section>
      <Terms :keys="['年化', '年化波動', '融資', '融券', '借券', '騰落線', 'McClellan', '200 日線']" v-if="full.on" />
  </div>
</template>

<script setup>
import { NButton, NTab, NTabs } from "naive-ui";
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../api.js";
import { full } from "../full.js";
import { explain } from "../explain.js";
import { loadTodo } from "../todo.js";
import Loading from "../components/Loading.vue";
import LineBars from "../components/market/LineBars.vue";
import SortTable from "../components/market/SortTable.vue";
import TabBar from "../components/market/TabBar.vue";
import HeatMap from "../components/market/HeatMap.vue";
import Scatter from "../components/market/Scatter.vue";
import Few from "../components/market/Few.vue";
import { accumText, flowGapText, fullCoverage, getFreshness, revenueNote, revenueSettled, revenueText } from "../freshness.js";
import { N, S, cls, last, md } from "../components/market/fmt.js";
import Legend from "../components/market/Legend.js";
import Terms from "../components/Terms.vue";
import StaleNote from "../components/StaleNote.vue";


const route = useRoute();
const router = useRouter();
// 他看的四頁；市場寬度、籌碼、月營收、隔夜美股（切到美股就有）、說明是 Claude 看的（full.js）
const tabs = [["ov", "總覽"], ["sec", "類股"], ["fl", "三大法人"], ["mv", "排行"],
  ...(full.on ? [["br", "市場寬度"], ["ch", "籌碼"], ["rev", "月營收"], ["us", "隔夜美股"], ["about", "說明"]] : [])];
const tab = computed(() => (tabs.some((t) => t[0] === route.query.tab) ? route.query.tab : "ov"));
const go = (t) => router.replace({ query: t === "ov" ? {} : { tab: t } });

const loading = ref(true);
const error = ref("");
const D = ref(null);
async function load() {
  loading.value = true; error.value = "";
  try {
    D.value = await api.get("/dashboard");
  } catch (e) {
    error.value = e.message;
  } finally { loading.value = false; }
}
// 今天卡：site.js todayTodo（今天頁、紅點同一套）；讀不到就不顯示
const todo = ref(null);
const fresh = ref(null);
onMounted(() => {
  load();
  loadTodo().then((t) => (todo.value = t)).catch(() => {});
  getFreshness().then((f) => (fresh.value = f)).catch(() => {});
});

// 加權 vs 一般股票：近 3 個月、半年、一年（基期不同，算進來的股票也不同）
const evOpts = [["60", "近 3 個月"], ["120", "近半年"], ["250", "近一年"]];
const evDays = ref("250");
const EV = computed(() => {
  const ps = D.value.eq_vs_index?.periods || {};
  return ps[evDays.value] || ps[Object.keys(ps).at(-1)] || null;
});
// 月營收收了幾家：每日更新算的新鮮度優先，沒有就用儀表板自己算的
const revCov = computed(() => {
  const f = fresh.value?.datasets?.revenue;
  if (f && f.reported != null) return f;
  const r = R.value?.pending || R.value;
  if (!r || r.prev_reported === undefined) return null;
  const m = String(r.latest_month);
  return { month: `${m.slice(0, 4)}-${m.slice(4)}`, reported: r.reported_common ?? r.reported, prev_reported: r.prev_reported, complete: r.complete, status: r.status, expected: r.expected, deadline: r.deadline };
});
// 籌碼歷史還短：圖要 20 天才好看，5 日、20 日變化要 6 天、21 天
const CHART_DAYS = 20;
const pts = (a) => (a || []).filter((v) => v != null).length;
const futDays = computed(() => pts(C.value?.fut_f));
const creditRun = computed(() => C.value?.credit_run ?? (C.value?.sbl_up?.length ? 99 : 0));
const accum = (a, need) => accumText(pts(a), need);

const B = computed(() => D.value.breadth);
const F = computed(() => D.value.flows);
const C = computed(() => D.value.chips);
const pcr = computed(() => {
  const i = C.value.pcr_oi.findIndex((v) => v != null);
  return i < 0 ? { dates: [], v: [] } : { dates: C.value.dates.slice(i), v: C.value.pcr_oi.slice(i) };
});
const M = computed(() => D.value.movers);
const R = computed(() => D.value.revenue);
const U = computed(() => D.value.us);
const O = computed(() => D.value.us && D.value.us.overnight);
const tx = computed(() => D.value.taiex.close);
const tchg = computed(() => (tx.value.at(-1) / tx.value.at(-2) - 1) * 100);
const hiIdx = computed(() => { const v = tx.value.map((x) => x ?? -Infinity); return v.indexOf(Math.max(...v)); });
const fromHi = computed(() => (tx.value.at(-1) / tx.value[hiIdx.value] - 1) * 100);
const netHL = computed(() => B.value.new_high.at(-1) - B.value.new_low.at(-1));
const fullIdx = computed(() => D.value.dates.indexOf(F.value.full_since));
const sectorOrder = computed(() => D.value.sectors.slice().sort((a, b) => b.share - a.share).map((s) => s.ind));
const headline = computed(() => {
  const a50 = last(B.value.above50), up = tchg.value >= 0;
  const move = `加權指數${up ? "漲" : "跌"} ${N(Math.abs(tchg.value), 1)}%`;
  const share = `${N(a50, 0)}% 的股票站上 50 日線`;
  if (a50 < 20) return `${move}，${up ? "但" : ""}只有 ${share}，多數股票還在跌`;
  if (a50 < 50) return `${move}，${up ? "但" : ""}只有 ${share}`;
  return `${move}，${up ? "" : "但"}${share}，多數股票偏強`;
});
const leaderMix = computed(() => Object.entries(D.value.leaders.mix).slice(0, 5).map(([k, v]) => `${k} ${v}`).join("、"));
const flInd = computed(() => Object.entries(D.value.flows_by_ind).map(([ind, v]) => ({ ind, ...v })));
// 算好的時間存的是 UTC，畫面寫台灣時間
const twTime = (s) => (s ? new Date(s).toLocaleString("sv-SE", { timeZone: "Asia/Taipei" }).slice(0, 16) : "—");
const ym = (m) => `${String(m).slice(0, 4)} 年 ${+String(m).slice(4)} 月`;

const flow = ref("foreign");
const flowOpts = [["外資", "foreign"], ["投信", "trust"], ["自營商", "dealer"]];
// 「k 天前」照日期找：最新一筆往前數 k 個交易日那天（陣列已經排到交易日上，沒資料的日子是 null），那天沒資料就是 null
const ago = (a, k) => {
  if (!a) return null;
  let i = a.length - 1;
  while (i >= 0 && a[i] == null) i--;
  return i - k >= 0 ? a[i - k] ?? null : null;
};
const dlt = (a, k) => { const b = ago(a, k), l = last(a); return b == null || l == null ? null : l - b; };
// 沒收齊的日子是空的，跳過（跟下面的排行一樣用收齊的 5 天）
const sum5 = (a) => a.filter((v) => v != null).slice(-5).reduce((s, v) => s + v, 0);
const neg = (a) => a.map((v) => (v == null ? null : -v));
const upDown = (v) => (v >= 0 ? "var(--up)" : "var(--down)");
const pctAxis = (v) => `${v}%`.replace("-", "−");
const pct0 = (v) => `${N(v, 0)}%`;
const absAxis = (v) => N(Math.abs(v), 0);

// 放成交值加權（x[k][1]）：標題在問錢在哪裡，台積電漲的那天半導體就要是漲的，和美股那張（類股 ETF）同一種；看更多數字時才加上右邊的中位數
const two = (k) => (v, x) => [[S(x[k][1], 1), cls(x[k][1])], ...(explain.on ? [[S(x[k][0], 1), cls(x[k][0])]] : [])];
const nameCol = { h: "股票", l: 1, g: (x) => x.id, f: (v, x) => [[x.name || x.id, "nm"], [x.id, "sid"]], to: (x) => `/stock/${x.id}`, td: "stack" };
const secCols = [
  { h: "類股", l: 1, g: (x) => x.ind, to: (x) => ({ path: "/screen", query: { ind: x.ind } }) },
  { h: "成交\n比重 %", g: (x) => x.share, f: (v) => N(v, 1) },
  { h: "是平常幾倍", full: true, g: (x) => x.share_vs20, f: (v) => `${N(v, 2)}×` },
  { h: "1 日\n漲跌 %", g: (x) => x.r1[1], f: two("r1") },
  { h: "5 日\n漲跌 %", g: (x) => x.r5[1], f: two("r5") },
  { h: "20 日\n漲跌 %", g: (x) => x.r20[1], f: two("r20") },
  { h: "60 日\n漲跌 %", full: true, g: (x) => x.r60[1], f: two("r60") },
  { h: "站上 50 日 %", full: true, g: (x) => x.above50, f: (v) => N(v, 0) },
  { h: "新高 / 新低", full: true, g: (x) => x.nh - x.nl, f: (v, x) => `${x.nh} / ${x.nl}` },
  { h: "檔數", full: true, g: (x) => x.n },
].filter((c) => full.on || !c.full); // full: true＝Claude 看的（full.js）
const idxCols = [
  { h: "類股指數", l: 1, g: (x) => x.name },
  { h: "收盤", g: (x) => x.close, f: (v) => N(v, 2) },
  { h: "1 日\n漲跌 %", g: (x) => x.r1, f: (v) => S(v, 2), c: cls },
  { h: "5 日\n漲跌 %", g: (x) => x.r5, f: (v) => S(v, 1), c: cls },
  { h: "20 日\n漲跌 %", g: (x) => x.r20, f: (v) => S(v, 1), c: cls },
];
const flowCols = [nameCol, { h: "億元", g: (x) => x.v, f: (v) => S(v, 1), c: cls }];
const streakCols = [nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "連買天數", g: (x) => x.days }, { h: "近 5 日（億）", g: (x) => x.v5, f: (v) => N(v, 1) }];
const flIndCols = [{ h: "類股", l: 1, g: (x) => x.ind },
  ...[["外資 1 日", "f1"], ["投信 1 日", "t1"], ["外資 5 日", "f5"], ["投信 5 日", "t5"]].map(([h2, k]) => ({ h: h2, g: (x) => x[k], f: (v) => S(v, 1), c: cls }))];
const mvBase = [
  nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "收盤", g: (x) => x.close, f: (v) => N(v, v < 100 ? 2 : 1) },
  { h: "1 日\n漲跌 %", g: (x) => x.ret, f: (v) => S(v, 1), c: cls },
];
const sblCols = [nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "億元", g: (x) => x.v, f: (v) => S(v, 1) }, { h: "5 日增減（張）", g: (x) => x.ld5, f: (v) => S(v, 0) },
  { h: "餘額（張）", g: (x) => x.lb, f: (v) => N(v, 0) }];
const mgCols = [nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "億元", g: (x) => x.v, f: (v) => S(v, 1) }, { h: "5 日增減（張）", g: (x) => x.md5, f: (v) => S(v, 0) },
  { h: "5 日\n漲跌 %", g: (x) => x.mp5, f: (v) => S(v, 1) }];
const toCol = { h: "成交\n（億）", g: (x) => x.to, f: (v) => N(v, 1) };
const yo = (v) => S(v, 1);
const revIndCols = [
  { h: "產業", l: 1, g: (x) => x.ind }, { h: "家數", g: (x) => x.n_yoy },
  { h: "年增中位數 %", g: (x) => x.median_yoy, f: yo, c: cls }, { h: "合計年增 %", g: (x) => x.total_yoy, f: yo, c: cls },
  { h: "年增為正 %", g: (x) => x.pos_pct, f: (v) => N(v, 0) }, { h: "創高家數", g: (x) => x.high12 },
];
const revCols = [
  nameCol, { h: "產業", l: 1, xs: 1, g: (x) => x.ind },
  { h: "營收（億）", g: (x) => x.rev, f: (v) => N(v, 1) }, { h: "年增 %", g: (x) => x.yoy, f: yo, c: cls },
  { h: "月增 %", g: (x) => x.mom, f: yo, c: cls }, { h: "20 日\n漲跌 %", g: (x) => x.ret20, f: yo, c: cls },
];
const revAccCols = [...revCols.slice(0, 4), { h: "近 3 月年增 %", xs: 1, g: (x) => x.yoy3, f: yo, c: cls },
  { h: "加速", g: (x) => x.accel, f: yo, c: cls }, revCols[5]];
</script>

<style scoped>
.head h1 { margin: 8px 0 4px; }
.head p { margin: 0 0 8px; }
.keep { white-space: nowrap; }
/* 三大法人三個數字各自一欄；電腦上那一格窄的時候字小一點才放得下 */
.three { display: grid; grid-template-columns: repeat(3, auto); align-content: center; justify-content: space-between; gap: 2px 8px; }
.three .d { grid-column: 1 / -1; }
@media (min-width: 601px) and (max-width: 1100px) { .three .v { font-size: var(--fs-body); } .three .k { font-size: var(--fs-micro); } }
.todaycard { display: grid; gap: 4px; color: var(--text); text-decoration: none; margin: 4px 0 12px; }
.todaycard.has { border-color: color-mix(in srgb, var(--warn) 55%, transparent); }
.todaycard .todo-item { font-size: var(--fs-body); }
.todaycard .muted { font-size: var(--fs-small); }
</style>
