<template>
  <Loading v-if="loading" />
  <div v-else-if="error" class="card error">市場資料載入失敗：{{ error }} <NButton size="small" @click="load">再試一次</NButton></div>
  <div v-else class="mk" :class="{ 'show-why': explain.on }">
    <!-- 分頁列放最上面（跟「我的」一樣）：只有總覽有大標題那句話和今天卡，換分頁時這一排才不會跳 -->
    <TabBar :value="tab" :tabs="tabs" aria-label="市場分頁" @update:value="go" />
    <header class="head">
      <h1 :class="{ hide: tab !== 'ov' }">{{ tab === "ov" ? (full.on ? headline : headline.split("，")[0]) : tabs.find((t) => t[0] === tab)[1] }}</h1>
      <p class="muted">{{ md(D.date) }} 收盤
        <template v-if="full.on && D.us">・美股 {{ D.us.date }} 收盤</template></p>
      <NButton v-if="full.on" text type="primary" class="whybtn" @click="explain.on = !explain.on">{{ explain.on ? "收起" : "更多數據" }}</NButton>
    </header>
    <StaleNote :date="D.date" what="市場資料" />
    <!-- 今天卡（審查 M1）：今天有沒有要你看的事，點了到「今天要做的事」。網站不對你的真錢出買賣建議，這裡不會有買賣。 -->
    <template v-if="tab === 'ov'">
      <RouterLink v-if="todo?.count" to="/today" class="card todaycard has">
        <strong>{{ todo.headline }}</strong>
        <span v-for="x in todo.items" :key="x.key" class="todo-item">・{{ x.text }}</span>
        <span class="muted">查看 →</span>
      </RouterLink>
    </template>

    <!-- 總覽 -->
    <section v-if="tab === 'ov'">
      <div class="tiles">
        <div class="tile"><div class="k">加權指數</div><div class="v" :class="cls(tchg)">{{ N(tx.at(-1), 0) }}</div>
          <div class="d dots"><span :class="cls(tchg)">{{ S(tchg, 2) }}%</span><span>距 {{ md(D.dates[hiIdx]) }} 高點 {{ S(fromHi, 1) }}%</span></div></div>
        <div class="tile"><div class="k">個股成交金額（億）</div><div class="v">{{ N(last(D.turnover.total), 0) }}</div>
          <div class="d dots"><span>20 日平均的 {{ N(last(D.turnover.vs20), 2) }} 倍</span><span v-if="last(D.turnover.tsmc_share) != null">台積電占 {{ N(last(D.turnover.tsmc_share), 1) }}%</span></div></div>
        <div class="tile three">
          <div v-for="[n, k] in flowOpts" :key="k"><div class="k">{{ n }}買賣超</div><div class="v" :class="cls(F[k].at(-1))">{{ S(F[k].at(-1), 1) }}{{ F[k].at(-1) == null ? "" : " 億" }}</div></div>
          <div v-if="F.foreign.at(-1) == null" class="d">{{ md(D.date) }} 資料不完整</div></div>
        <div class="tile more"><div class="k">上漲 / 下跌家數</div>
          <div class="v"><span class="pos">{{ N(B.adv.at(-1), 0) }}</span> / <span class="neg">{{ N(B.dec.at(-1), 0) }}</span></div>
          <div class="d">上漲股票成交金額占 {{ N(last(B.up_volume_pct), 0) }}%・漲停 {{ N(B.limit_up.at(-1), 0) }} 家</div></div>
        <div class="tile more"><div class="k">52 週新高 − 新低家數</div><div class="v" :class="cls(netHL)">{{ S(netHL, 0) }}</div>
          <div class="d">新高 {{ B.new_high.at(-1) }}、新低 {{ B.new_low.at(-1) }}・5 日前新低 {{ B.new_low.at(-6) }}</div></div>
        <div class="tile more"><div class="k">站上 50 日線</div><div class="v">{{ N(last(B.above50), 0) }}%</div>
          <div class="d">200 日線 {{ N(last(B.above200), 0) }}%・20 日線 {{ N(last(B.above20), 0) }}%</div></div>
      </div>
      <div class="card"><h3>加權指數與個股漲跌幅</h3>
        <template v-if="EV">
          <NTabs v-model:value="evDays" type="segment" size="small" class="opts">
            <NTab v-for="o in evOpts" :key="o[0]" :name="o[0]">{{ o[1] }}</NTab>
          </NTabs>
          <p class="why">個股漲跌幅中位數＝{{ md(EV.start) }} 已上市、前 20 日日均成交金額 {{ N(D.eq_vs_index.min_turnover / 1e4, 0) }} 萬以上的 {{ N(EV.n, 0) }} 檔普通股，從那天持有到現在，報酬率的中位數；個股平均（等權）＝每檔買一樣多的錢。中位數明顯低於加權指數，代表指數是少數大型股拉上去的。{{ md(EV.start) }}＝100。</p>
          <Legend :items="[['加權指數', 'var(--c1)'], ['個股漲跌幅中位數', 'var(--c2)'], ...(explain.on ? [['個股平均（等權）', 'var(--c5)', true]] : [])]" />
          <LineBars :dates="EV.dates" :height="260" :refs="[100]" :tfmt="(v) => `${N(v - 100, 1)}%`"
            :series="[{ n: '加權指數', c: 'var(--c1)', v: EV.taiex }, { n: '個股中位數', c: 'var(--c2)', v: EV.median }, ...(explain.on ? [{ n: '個股平均（等權）', c: 'var(--c5)', v: EV.mean, sw: 1.5, dash: '4 3' }] : [])]" />
          <p class="muted small">{{ evOpts.find((o) => o[0] === evDays)[1] }}：加權指數 <span :class="cls(last(EV.taiex) - 100)">{{ S(last(EV.taiex) - 100, 1) }}%</span>、個股漲跌幅中位數 <span :class="cls(last(EV.median) - 100)">{{ S(last(EV.median) - 100, 1) }}%</span><template v-if="explain.on">、個股平均（等權） <span :class="cls(last(EV.mean) - 100)">{{ S(last(EV.mean) - 100, 1) }}%</span></template></p>
        </template>
        <template v-else>
          <p class="why">個股漲跌幅中位數的計算方式改過，下次每日更新後才會顯示。一年前＝100。</p>
          <LineBars :dates="D.dates" :height="260" :refs="[100]" :series="[{ n: '加權指數', c: 'var(--c1)', v: D.taiex_index }]"
            :extra="(i) => `加權指數點位 ${N(tx[i], 0)}`" />
        </template></div>
      <div v-if="full.on" class="grid2">
        <div class="card"><h3>站上均線的股票比例</h3>
          <p class="why">站上 50 日線比例低於 20% 通常是超賣，回到 50% 以上代表多數股票轉強。</p>
          <Legend :items="[['20 日', 'var(--c1)'], ['50 日', 'var(--c2)'], ['200 日', 'var(--c5)']]" />
          <LineBars :dates="D.dates" :lo="0" :hi="100" :yfmt="pctAxis" :tfmt="pct0"
            :series="[{ n: '站上 20 日', c: 'var(--c1)', v: B.above20, sw: 1.5 }, { n: '站上 50 日', c: 'var(--c2)', v: B.above50 }, { n: '站上 200 日', c: 'var(--c5)', v: B.above200 }]" /></div>
        <div class="card"><h3>各類股站上 50 日線的股票比例</h3>
          <p class="why">近 {{ D.sector_heat.dates.length }} 日，成交比重前 14 大類股。</p>
          <HeatMap :dates="D.sector_heat.dates" :rows="D.sector_heat.rows" :order="sectorOrder" :limit="14" /></div>
      </div>
    </section>

    <!-- 市場寬度 -->
    <section v-if="tab === 'br'">
      <div class="grid2">
        <div class="card"><h3>騰落線</h3><p class="why">上漲家數減下跌家數的累計。指數創新高但騰落線未創新高，代表由少數股票撐盤。</p>
          <LineBars :dates="D.dates" :series="[{ n: '騰落線', c: 'var(--c1)', v: B.ad_line }]" :tfmt="(v) => N(v, 0)"
            :extra="(i) => `當天上漲 ${B.adv[i]}、下跌 ${B.dec[i]}`" /></div>
        <div class="card"><h3>52 週新高、新低家數</h3><p class="why">新低家數暴增常出現在恐慌賣壓；新高家數回升代表出現新主流。</p>
          <Legend :items="[['新高', 'var(--up)'], ['新低', 'var(--down)']]" />
          <LineBars :dates="D.dates" zero :yfmt="absAxis" :tfmt="(v) => `${N(Math.abs(v), 0)} 家`"
            :series="[{ n: '新高', type: 'bar', c: 'var(--up)', v: B.new_high }, { n: '新低', type: 'bar', c: 'var(--down)', v: neg(B.new_low) }]" /></div>
        <div class="card"><h3>McClellan 擺盪指標</h3><p class="why">漲跌家數的短中期動能差，正值代表市場寬度轉強。</p>
          <LineBars :dates="D.dates" zero :series="[{ n: 'McClellan', type: 'bar', c: upDown, v: B.mcclellan }]" /></div>
        <div class="card"><h3>上漲股票成交金額占比</h3><p class="why">超過 90% 代表買盤全面進場，連續出現常在底部。</p>
          <LineBars :dates="D.dates" :lo="0" :hi="100" :refs="[90, 10]" :yfmt="pctAxis" :tfmt="pct0"
            :series="[{ n: '上漲股票成交金額占比', type: 'bar', c: 'var(--c1)', v: B.up_volume_pct }]" /></div>
        <div class="card"><h3>漲停、跌停家數</h3><p class="why">反映市場投機熱度，漲停家數暴增常出現在反彈第一天。</p>
          <Legend :items="[['漲停', 'var(--up)'], ['跌停', 'var(--down)']]" />
          <LineBars :dates="D.dates" zero :yfmt="absAxis" :tfmt="(v) => `${N(Math.abs(v), 0)} 家`"
            :series="[{ n: '漲停', type: 'bar', c: 'var(--up)', v: B.limit_up }, { n: '跌停', type: 'bar', c: 'var(--down)', v: neg(B.limit_down) }]" /></div>
        <div class="card"><h3>波動率</h3><p class="why">20 日年化歷史波動率，數值越高代表市場波動越大。</p>
          <Legend :items="[['加權指數', 'var(--c1)'], ['個股中位數', 'var(--c2)']]" />
          <LineBars :dates="D.dates" :yfmt="pctAxis" :tfmt="pct0"
            :series="[{ n: '加權指數', c: 'var(--c1)', v: D.vol.taiex_20d }, { n: '個股中位數', c: 'var(--c2)', v: D.vol.median_stock_20d }]" /></div>
      </div>
      <div class="card"><h3>大盤強弱分項分數</h3>
        <Legend :items="[['趨勢', 'var(--c1)'], ['寬度', 'var(--c2)'], ['強勢股比例', 'var(--c3)'], ['寬度動能', 'var(--c5)']]" />
        <LineBars :dates="D.dates" :lo="0" :hi="100" :extra="(i) => `綜合分數 ${N(D.regime.score[i], 1)}`"
          :series="[{ n: '趨勢', c: 'var(--c1)', v: D.regime.trend }, { n: '寬度', c: 'var(--c2)', v: D.regime.breadth }, { n: '強勢股比例', c: 'var(--c3)', v: D.regime.uptrend }, { n: '寬度動能', c: 'var(--c5)', v: D.regime.breadth_momentum, sw: 1.5 }]" /></div>
    </section>

    <!-- 類股 -->
    <section v-if="tab === 'sec'">
      <div v-if="full.on && D.indices && D.indices.length" class="card"><h3>證交所類股指數</h3>
        <p class="why">上市類股指數。5 日、20 日漲跌幅要等資料累積夠了才會顯示。</p>
        <SortTable :cols="idxCols" :rows="D.indices" :sort="2" :limit="12" unit="類" /></div>
      <div class="card"><h3>類股成交比重</h3>
        <p class="why">漲跌幅左邊是成交金額加權，右邊是類股裡個股的中位數；差很多代表是少數大型股帶動。成交比重高於前 20 日平均（倍數大於 1）代表資金流入。點欄位名稱可以排序。</p>
        <SortTable :cols="secCols" :rows="D.sectors" :sort="1" :limit="12" unit="類" remember="tw-sectors" /></div>
      <div v-if="full.on" class="card"><h3>各類股站上 50 日線的股票比例</h3>
        <HeatMap :dates="D.sector_heat.dates" :rows="D.sector_heat.rows" :order="sectorOrder" /></div>
    </section>

    <!-- 三大法人 -->
    <section v-if="tab === 'fl'">
      <p v-if="fullIdx > 0" class="stale-line">{{ md(F.full_since) }} 之前（灰底）的資料不完整。</p>
      <p v-if="flowGapText(D.dates, F.foreign)" class="stale-line">{{ flowGapText(D.dates, F.foreign) }}</p>
      <div class="tiles">
        <div class="tile"><div class="k">外資買賣超 {{ md(D.date) }}</div><div class="v" :class="cls(F.foreign.at(-1))">{{ S(F.foreign.at(-1), 1) }} 億</div>
          <div class="d more">占成交金額 {{ S(F.foreign_pct_turnover.at(-1), 2) }}%</div></div>
        <div class="tile"><div class="k">外資近 5 日買賣超</div><div class="v" :class="cls(sum5(F.foreign))">{{ S(sum5(F.foreign), 0) }} 億</div></div>
        <div class="tile"><div class="k">投信買賣超 {{ md(D.date) }}</div><div class="v" :class="cls(F.trust.at(-1))">{{ S(F.trust.at(-1), 1) }} 億</div></div>
        <div class="tile"><div class="k">自營商買賣超 {{ md(D.date) }}</div><div class="v" :class="cls(F.dealer.at(-1))">{{ S(F.dealer.at(-1), 1) }} 億</div></div>
      </div>
      <div class="card"><h3>每日買賣超（億元）</h3>
        <NTabs v-model:value="flow" type="segment" size="small" class="opts">
          <NTab v-for="o in flowOpts" :key="o[1]" :name="o[1]">{{ o[0] }}</NTab>
        </NTabs>
        <LineBars :dates="D.dates" zero :shade-to="fullIdx" :tfmt="(v) => `${S(v, 1)} 億`"
          :extra="(i) => `共 ${N(F.coverage[i], 0)} 檔`"
          :series="[{ n: flowOpts.find((o) => o[1] === flow)[0], type: 'bar', c: upDown, v: F[flow] }]" /></div>
      <div class="grid2">
        <div class="card"><h3>外資近 5 日買超排行（億元）</h3><SortTable :cols="flowCols" :rows="F.top_foreign_buy_5d" /></div>
        <div class="card"><h3>外資近 5 日賣超排行（億元）</h3><SortTable :cols="flowCols" :rows="F.top_foreign_sell_5d" /></div>
        <div v-if="full.on" class="card"><h3>投信連續買超</h3><p class="why">投信連續買超常與新基金布局、季底作帳有關。</p>
          <SortTable :cols="streakCols" :rows="F.trust_streaks" :sort="2" /></div>
        <div class="card"><h3>投信近 5 日買超排行（億元）</h3><SortTable :cols="flowCols" :rows="F.top_trust_buy_5d" /></div>
      </div>
      <div v-if="full.on" class="card"><h3>各類股法人買賣超（億元）</h3><SortTable :cols="flIndCols" :rows="flInd" :sort="1" :limit="12" unit="類" /></div>
    </section>

    <!-- 籌碼：期貨、選擇權、融資、借券 -->
    <section v-if="tab === 'ch'">
      <div v-if="!C" class="card">期貨、選擇權、融資和借券資料尚未更新，晚上更新後才會顯示。</div>
      <template v-else>
        <p class="muted small">期貨選擇權 {{ md(C.dates.at(-1)) }}・融資借券 {{ C.credit_date ? md(C.credit_date) : "—" }}
          <template v-if="futDays < CHART_DAYS || creditRun < 21">・已累積資料：期貨選擇權 {{ futDays }} 天、融資借券連續 {{ creditRun }} 天，不夠的地方顯示「資料累積中」。</template></p>
        <div class="tiles">
          <div class="tile"><div class="k">外資台指期淨未平倉</div>
            <div class="v" :class="cls(last(C.fut_f))">{{ S(last(C.fut_f), 0) }} 口</div>
            <div class="d">較前日 <span :class="cls(dlt(C.fut_f, 1))">{{ S(dlt(C.fut_f, 1), 0) }}</span>・約 {{ S(last(C.fut_f_amt), 0) }} 億</div>
            <div v-if="dlt(C.fut_f, 1) == null" class="d">{{ accum(C.fut_f, 2) || "前一交易日無資料" }}</div></div>
          <div class="tile"><div class="k">投信台指期淨未平倉</div>
            <div class="v" :class="cls(last(C.fut_t))">{{ S(last(C.fut_t), 0) }} 口</div>
            <div class="d">較前日 <span :class="cls(dlt(C.fut_t, 1))">{{ S(dlt(C.fut_t, 1), 0) }}</span>・自營商 <span :class="cls(last(C.fut_d))">{{ S(last(C.fut_d), 0) }}</span> 口</div></div>
          <div class="tile"><div class="k">外資選擇權 買權／賣權（億，正＝買方）</div>
            <div class="v"><span :class="cls(last(C.opt_f_call))">{{ S(last(C.opt_f_call), 1) }}</span> / <span :class="cls(last(C.opt_f_put))">{{ S(last(C.opt_f_put), 1) }}</span></div></div>
          <div class="tile"><div class="k">買賣權未平倉比（P/C）</div>
            <div class="v">{{ N(last(C.pcr_oi), 0) }}%</div>
            <div class="d">20 日前 {{ ago(C.pcr_oi, 20) == null ? accum(C.pcr_oi, 21) || "—" : `${N(ago(C.pcr_oi, 20), 0)}%` }}・成交量比 {{ N(last(C.pcr_vol), 0) }}%</div></div>
          <div class="tile"><div class="k">上市融資餘額（億）</div>
            <div class="v">{{ N(last(C.margin_amt), 0) }}</div>
            <div class="d">5 日 <span :class="cls(dlt(C.margin_amt, 5))">{{ S(dlt(C.margin_amt, 5), 0) }}</span> 億・20 日 <span :class="cls(dlt(C.margin_amt, 20))">{{ S(dlt(C.margin_amt, 20), 0) }}</span> 億</div>
            <div v-if="dlt(C.margin_amt, 20) == null" class="d">20 日增減：{{ accum(C.margin_amt, 21) || "當日無資料" }}</div></div>
          <div v-if="C.sbl_total" class="tile"><div class="k">借券賣出餘額（萬張）<template v-if="C.sbl_total.date && C.sbl_total.date !== C.credit_date">・{{ C.sbl_total.date.slice(5) }}</template></div>
            <div class="v">{{ N(last(C.sbl_total.v), 0) }}</div>
            <div class="d">5 日 {{ S(dlt(C.sbl_total.v, 5), 1) }}・20 日 {{ S(dlt(C.sbl_total.v, 20), 1) }} 萬張</div>
            <div v-if="dlt(C.sbl_total.v, 20) == null" class="d">20 日增減：{{ accum(C.sbl_total.v, 21) || "當日無資料" }}</div></div>
        </div>
        <div class="grid2">
          <div class="card"><h3>外資台指期淨未平倉（口）</h3>
            <p class="why">負值是淨空單。外資買超現貨、同時增加期貨空單，多半是避險；賣超現貨又增加期貨空單，代表看空。</p>
            <Few :dates="C.dates" :values="[C.fut_f]" :names="['外資']" :fmt="(v) => `${S(v, 0)} 口`" :need="CHART_DAYS">
            <LineBars :dates="C.dates" zero :tfmt="(v) => `${S(v, 0)} 口`" :extra="(i) => `加權指數 ${N(C.taiex && C.taiex[i], 0)}`"
              :series="[{ n: '外資', type: 'bar', c: upDown, v: C.fut_f }]" /></Few></div>
          <div class="card"><h3>投信、自營商台指期淨未平倉（口）</h3>
            <p class="why">投信的期貨多半是基金避險；自營商口數比較少、變動比較快，常跟著當天盤勢調整。</p>
            <Legend :items="[['投信', 'var(--c1)'], ['自營商', 'var(--c2)']]" />
            <Few :dates="C.dates" :values="[C.fut_t, C.fut_d]" :names="['投信', '自營商']" :fmt="(v) => `${S(v, 0)} 口`" :need="CHART_DAYS">
            <LineBars :dates="C.dates" zero :tfmt="(v) => `${S(v, 0)} 口`"
              :series="[{ n: '投信', c: 'var(--c1)', v: C.fut_t }, { n: '自營商', c: 'var(--c2)', v: C.fut_d }]" /></Few></div>
          <div class="card"><h3>外資台指選擇權淨未平倉（億元）</h3>
            <p class="why">買權淨買、賣權淨賣偏多；賣權淨買增加，代表外資避險需求升高。</p>
            <Legend :items="[['買權', 'var(--up)'], ['賣權', 'var(--down)']]" />
            <Few :dates="C.dates" :values="[C.opt_f_call, C.opt_f_put]" :names="['買權', '賣權']" :fmt="(v) => `${S(v, 1)} 億`" :need="CHART_DAYS">
            <LineBars :dates="C.dates" zero :tfmt="(v) => `${S(v, 1)} 億`"
              :series="[{ n: '買權', c: 'var(--up)', v: C.opt_f_call }, { n: '賣權', c: 'var(--down)', v: C.opt_f_put }]" /></Few></div>
          <div class="card"><h3>買賣權未平倉比（%）</h3>
            <p v-if="pcr.dates.length < 40" class="why">期交所只提供近一個月的資料，之後每天累積。結算日（每月第三個週三）未平倉量會下降，比值波動比較大。</p>
            <p class="why">全市場賣權未平倉 ÷ 買權未平倉。比值升高偏多、急降偏空，主要看變化。</p>
            <Few :dates="pcr.dates" :values="[pcr.v]" :names="['未平倉比']" :fmt="(v) => `${N(v, 1)}%`" :need="CHART_DAYS">
            <LineBars :dates="pcr.dates" :refs="[100]" :tfmt="(v) => `${N(v, 1)}%`"
              :series="[{ n: '未平倉比', c: 'var(--c1)', v: pcr.v }]" /></Few></div>
          <div class="card"><h3>上市融資餘額（億元）</h3>
            <p class="why">融資多半是散戶。指數上漲、融資大增，代表散戶追高；指數下跌、融資大減，代表斷頭賣壓，籌碼變乾淨。</p>
            <Few :dates="C.dates" :values="[C.margin_amt]" :names="['融資餘額']" :fmt="(v) => `${N(v, 1)} 億`" :need="CHART_DAYS">
            <LineBars :dates="C.dates" :tfmt="(v) => `${N(v, 1)} 億`" :extra="(i) => `加權指數 ${N(C.taiex && C.taiex[i], 0)}`"
              :series="[{ n: '融資餘額', c: 'var(--c1)', v: C.margin_amt }]" /></Few></div>
          <div v-if="C.sbl_total" class="card"><h3>借券賣出餘額（萬張，上市櫃合計）</h3>
            <p class="why">借券賣出多半是法人放空或避險。餘額一直增加代表空單越來越多；大量回補時常常會反彈。</p>
            <Few :dates="C.sbl_total.dates" :values="[C.sbl_total.v]" :names="['借券賣出餘額']" :fmt="(v) => `${N(v, 1)} 萬張`" :need="CHART_DAYS">
            <LineBars :dates="C.sbl_total.dates" :tfmt="(v) => `${N(v, 1)} 萬張`"
              :series="[{ n: '借券賣出餘額', c: 'var(--c5)', v: C.sbl_total.v }]" /></Few></div>
        </div>
        <div class="grid2">
          <div class="card"><h3>借券賣出 5 日增加排行（億元）</h3>
            <p class="why">法人放空增加的股票。股價沒跌、空單卻一直增加，要留意。</p>
            <p v-if="creditRun < 6" class="muted">5 日變化{{ accumText(creditRun, 6) }}。</p>
            <SortTable v-else :cols="sblCols" :rows="C.sbl_up || []" /></div>
          <div class="card"><h3>借券賣出 5 日減少排行（億元）</h3>
            <p class="why">法人回補空單的股票，常代表看法轉變。</p>
            <p v-if="creditRun < 6" class="muted">5 日變化{{ accumText(creditRun, 6) }}。</p>
            <SortTable v-else :cols="sblCols" :rows="C.sbl_down || []" /></div>
          <div class="card"><h3>融資 5 日增加排行（億元）</h3>
            <p class="why">散戶加碼的股票。股價沒漲、融資卻一直增加，代表籌碼凌亂。</p>
            <p v-if="creditRun < 6" class="muted">5 日變化{{ accumText(creditRun, 6) }}。</p>
            <SortTable v-else :cols="mgCols" :rows="C.margin_up || []" /></div>
          <div class="card"><h3>融資 5 日減少排行（億元）</h3>
            <p class="why">融資減少的股票。股價穩住、融資大減，代表浮額清洗。</p>
            <p v-if="creditRun < 6" class="muted">5 日變化{{ accumText(creditRun, 6) }}。</p>
            <SortTable v-else :cols="mgCols" :rows="C.margin_down || []" /></div>
        </div>
      </template>
    </section>

    <!-- 異常個股 -->
    <section v-if="tab === 'mv'">
      <div class="grid2">
        <div v-if="full.on" class="card"><h3>爆量股</h3><p class="why">量比＝當日成交金額 ÷ 前 20 日平均。沒有消息卻爆量，常代表主力進場。</p>
          <SortTable :cols="[...mvBase, { h: '量比', g: (x) => x.spike, f: (v) => `${N(v, 1)}×` }, { h: '5日\n漲跌%', g: (x) => x.ret5, f: (v) => S(v, 1), c: cls }]" :rows="M.spikes" :sort="4" /></div>
        <div class="card"><h3>成交金額排行</h3><p class="why">依當日成交金額排序，含 ETF。</p>
          <SortTable :cols="[...mvBase, toCol]" :rows="M.turnover_top" :sort="4" /></div>
        <div class="card"><h3>個股漲幅排行（日均成交 5,000 萬以上）</h3><SortTable :cols="[...mvBase, toCol]" :rows="M.up" /></div>
        <div class="card"><h3>個股跌幅排行（日均成交 5,000 萬以上）</h3><SortTable :cols="[...mvBase, toCol]" :rows="M.down" /></div>
      </div>
      <div v-if="full.on" class="card"><h3>近半年強勢股</h3>
        <p class="why">共 {{ D.leaders.n }} 檔，{{ N(D.leaders.above50, 0) }}% 站上 50 日線。類股分布：{{ leaderMix }}。</p>
        <SortTable :cols="[...mvBase, { h: '近半年\n漲跌%', g: (x) => x.mom, f: (v) => S(v, 0), c: cls }, { h: '5日\n漲跌%', g: (x) => x.ret5, f: (v) => S(v, 1), c: cls }]" :rows="D.leaders.top" :sort="4" :limit="12" /></div>
    </section>

    <!-- 月營收 -->
    <section v-if="tab === 'rev'">
      <template v-if="R">
        <p v-if="revCov" :class="revenueNote(revCov) ? 'banner' : 'muted small'">{{ revenueText(revCov) }}<template v-if="R.pending">。{{ revenueSettled(R) }}</template><template v-else-if="revenueNote(revCov)">{{ revCov.complete === false ? "（其他公司會陸續公布，每天更新）" : "" }}，下面的家數比例可能不正確。</template></p>
        <div class="tiles">
          <div class="tile"><div class="k">年增率為正的公司</div><div class="v">{{ N(R.pos_yoy_pct, 0) }}%</div><div class="d">{{ ym(R.latest_month) }}・{{ N(R.with_yoy, 0) }} 家有去年同期資料</div></div>
          <div class="tile"><div class="k">年增率中位數</div><div class="v" :class="cls(R.median_yoy)">{{ S(R.median_yoy, 1) }}%</div></div>
          <div class="tile"><div class="k">營收創近 12 個月新高</div><div class="v">{{ N(R.high12_count, 0) }} 家</div></div>
          <div v-if="R.tsmc && R.tsmc[0]" class="tile"><div class="k">台積電{{ R.tsmc_month ? `（${R.tsmc_month % 100} 月）` : "" }}</div><div class="v">{{ N(R.tsmc[0].rev, 0) }} 億</div>
            <div class="d">年增 <span :class="cls(R.tsmc[0].yoy)">{{ S(R.tsmc[0].yoy, 1) }}%</span>、月增 <span :class="cls(R.tsmc[0].mom)">{{ S(R.tsmc[0].mom, 1) }}%</span></div></div>
          <div class="tile"><div class="k">半導體（不含台積電）年增率</div><div class="v" :class="cls(R.semi_ex_tsmc_yoy)">{{ S(R.semi_ex_tsmc_yoy, 1) }}%</div></div>
        </div>
        <div class="grid2">
          <div class="card"><h3>各類股營收年增率</h3><p class="why">年增率為正的公司比例，可以看成長是不是全面。</p>
            <SortTable :cols="revIndCols" :rows="R.by_ind" :sort="2" :limit="12" unit="類" /></div>
          <div class="card"><h3>營收創近 12 個月新高</h3><p class="why">右邊那欄是股價近 20 日漲跌幅。已排除去年同月營收太低的公司。</p>
            <SortTable :cols="revCols" :rows="R.highs" :sort="3" :limit="12" /></div>
        </div>
        <div class="card"><h3>營收年增率加速排行</h3><p class="why">最新單月年增率減前三個月平均年增率。已排除去年同月營收太低的公司。</p>
          <SortTable :cols="revAccCols" :rows="R.accel_top" :sort="5" :limit="12" /></div>
      </template>
      <p v-else class="card muted">尚無月營收資料。</p>
    </section>

    <!-- 美股 -->
    <section v-if="tab === 'us'">
      <template v-if="U">
        <div class="tiles">
          <div class="tile"><div class="k">QQQ 前一交易日</div><div class="v" :class="cls(U.QQQ.ret1)">{{ S(U.QQQ.ret1, 2) }}%</div><div class="d">200 日線乖離率 {{ S(U.QQQ.dist200, 1) }}%</div></div>
          <div class="tile"><div class="k">SPY 前一交易日</div><div class="v" :class="cls(U.SPY.ret1)">{{ S(U.SPY.ret1, 2) }}%</div><div class="d">200 日線乖離率 {{ S(U.SPY.dist200, 1) }}%</div></div>
          <div class="tile"><div class="k">QQQ 距 52 週高點</div><div class="v">{{ S(last(U.QQQ.dd), 1) }}%</div><div class="d">20 日波動率 {{ N(U.QQQ.vol20, 0) }}%</div></div>
          <div class="tile"><div class="k">QQQ 相對 SPY（50 日）</div><div class="v" :class="cls(U.qqq_spy_50d)">{{ S(U.qqq_spy_50d, 1) }}%</div><div class="d">負值＝科技股落後</div></div>
        </div>
        <div class="grid2">
          <div class="card"><h3>QQQ 與 200 日線</h3><p class="why">美股科技股的長期趨勢。</p>
            <Legend :items="[['QQQ', 'var(--c1)'], ['200 日線', 'var(--muted)']]" />
            <LineBars :dates="U.dates" :series="[{ n: 'QQQ', c: 'var(--c1)', v: U.QQQ.close }, { n: '200 日線', c: 'var(--muted)', v: U.QQQ.ma200, sw: 1.5 }]" /></div>
          <div class="card"><h3>距 52 週高點跌幅</h3>
            <Legend :items="[['QQQ', 'var(--c1)'], ['SPY', 'var(--c2)']]" />
            <LineBars :dates="U.dates" :hi="0" :yfmt="pctAxis" :tfmt="(v) => `${N(v, 1)}%`"
              :series="[{ n: 'QQQ', c: 'var(--c1)', v: U.QQQ.dd }, { n: 'SPY', c: 'var(--c2)', v: U.SPY.dd }]" /></div>
          <div class="card"><h3>QQQ / SPY 相對強度</h3><p class="why">上升代表科技股領漲，下降代表資金轉到其他類股。一年前＝100。</p>
            <LineBars :dates="U.dates" :refs="[100]" :series="[{ n: 'QQQ / SPY', c: 'var(--c1)', v: U.qqq_spy }]" /></div>
          <div class="card"><h3>美股前一晚 vs 台股隔天</h3>
            <p class="why">過去 {{ O.n }} 天，QQQ 前一晚漲 1%，台股隔天收盤平均漲 {{ N(O.beta_cc, 2) }}%、開盤平均漲 {{ N(O.beta_gap, 2) }}%（相關係數 {{ N(O.corr_cc, 2) }}）。黃點是最近一天。</p>
            <Scatter :points="O.scatter" :beta="O.beta_cc" /></div>
        </div>
      </template>
      <p v-else class="card muted">尚無美股資料。</p>
    </section>

    <!-- 說明 -->
    <section v-if="tab === 'about'">
      <div class="card"><h3>這頁的資料</h3>
        <ul class="list">
          <li>每天收盤後更新，資料有：上市櫃全部股票的價量（還原除權息）、三大法人、月營收、證交所類股指數、美股 QQQ 和 SPY。</li>
          <li>籌碼分頁：期交所的台指期、台指選擇權三大法人未平倉和買賣權比，證交所、櫃買中心的融資融券和借券賣出餘額。融資金額只有上市；借券、融資個股是上市櫃都有。</li>
          <li>市場寬度、類股、排行（成交金額排行除外）只算普通股；漲跌幅排行要近 20 日日均成交金額 5,000 萬以上。</li>
          <li>類股用的是證交所、櫃買中心公司基本資料裡的產業別（例如廣達是電腦及週邊設備業、欣興是電子零組件業）；查不到的用原本的分類，還是沒有就列在「未分類」。</li>
          <li>成交金額、市場寬度、新高新低家數只算普通股（不含 ETF）。52 週新高＝上市滿 250 個交易日、還原收盤價創近 250 日新高，和選股的「距52週高點」算法一樣。</li>
          <li>加權指數與個股漲跌幅：起算那天已上市、前 20 日日均成交金額 2,000 萬以上的普通股，持有到現在報酬率的中位數；之後才上市的不算，中途下市的用最後收盤價算。</li>
          <li>三大法人從 2026/12/17 起是全市場的資料；月營收在每月 10 日前陸續公布，每天更新，10 日後收到的家數不到上市櫃普通股 95% 就標「資料不完整」。公布期間，比例和名單先用上個月的資料；選股、個股、持股分析裡還沒公布的公司，先顯示上個月的數字並標月份。</li>
          <li>資料更新時間：{{ twTime(D.computed_at) }}。</li>
        </ul></div>
    </section>
      <Terms :keys="['年化', '年化波動', '融資', '融券', '借券', '騰落線', 'McClellan', '200 日線', '量比', '乖離率']" v-if="full.on" />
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
import { accumText, flowGapText, getFreshness, revenueNote, revenueSettled, revenueText } from "../freshness.js";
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
const evOpts = [["60", "近 3 個月"], ["120", "近半年"], ["250", "近 1 年"]];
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
  if (a50 < 20) return `${move}，${up ? "但" : ""}只有 ${share}，多數股票偏弱`;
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
  { h: "成交\n比重%", g: (x) => x.share, f: (v) => N(v, 1) },
  { h: "較20日\n平均倍數", full: true, g: (x) => x.share_vs20, f: (v) => `${N(v, 2)}×` },
  { h: "1日\n漲跌%", g: (x) => x.r1[1], f: two("r1") },
  { h: "5日\n漲跌%", g: (x) => x.r5[1], f: two("r5") },
  { h: "20日\n漲跌%", g: (x) => x.r20[1], f: two("r20") },
  { h: "60日\n漲跌%", full: true, g: (x) => x.r60[1], f: two("r60") },
  { h: "站上\n50日線%", full: true, g: (x) => x.above50, f: (v) => N(v, 0) },
  { h: "52週\n新高/新低", full: true, g: (x) => x.nh - x.nl, f: (v, x) => `${x.nh} / ${x.nl}` },
  { h: "檔數", full: true, g: (x) => x.n },
].filter((c) => full.on || !c.full); // full: true＝Claude 看的（full.js）
const idxCols = [
  { h: "類股指數", l: 1, g: (x) => x.name },
  { h: "收盤", g: (x) => x.close, f: (v) => N(v, 2) },
  { h: "1日\n漲跌%", g: (x) => x.r1, f: (v) => S(v, 2), c: cls },
  { h: "5日\n漲跌%", g: (x) => x.r5, f: (v) => S(v, 1), c: cls },
  { h: "20日\n漲跌%", g: (x) => x.r20, f: (v) => S(v, 1), c: cls },
];
const flowCols = [nameCol, { h: "買賣超\n（億）", g: (x) => x.v, f: (v) => S(v, 1), c: cls }];
const streakCols = [nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "連買天數", g: (x) => x.days }, { h: "近5日\n（億）", g: (x) => x.v5, f: (v) => N(v, 1) }];
const flIndCols = [{ h: "類股", l: 1, g: (x) => x.ind },
  ...[["外資\n1日", "f1"], ["投信\n1日", "t1"], ["外資\n5日", "f5"], ["投信\n5日", "t5"]].map(([h2, k]) => ({ h: h2, g: (x) => x[k], f: (v) => S(v, 1), c: cls }))];
const mvBase = [
  nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "收盤", g: (x) => x.close, f: (v) => N(v, v < 100 ? 2 : 1) },
  { h: "1日\n漲跌%", g: (x) => x.ret, f: (v) => S(v, 1), c: cls },
];
const sblCols = [nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "億元", g: (x) => x.v, f: (v) => S(v, 1) }, { h: "5日增減\n（張）", g: (x) => x.ld5, f: (v) => S(v, 0) },
  { h: "餘額（張）", g: (x) => x.lb, f: (v) => N(v, 0) }];
const mgCols = [nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "億元", g: (x) => x.v, f: (v) => S(v, 1) }, { h: "5日增減\n（張）", g: (x) => x.md5, f: (v) => S(v, 0) },
  { h: "5日\n漲跌%", g: (x) => x.mp5, f: (v) => S(v, 1) }];
const toCol = { h: "成交金額\n（億）", g: (x) => x.to, f: (v) => N(v, 1) };
const yo = (v) => S(v, 1);
const revIndCols = [
  { h: "類股", l: 1, g: (x) => x.ind }, { h: "家數", g: (x) => x.n_yoy },
  { h: "年增率\n中位數%", g: (x) => x.median_yoy, f: yo, c: cls }, { h: "合計\n年增率%", g: (x) => x.total_yoy, f: yo, c: cls },
  { h: "年增率\n為正%", g: (x) => x.pos_pct, f: (v) => N(v, 0) }, { h: "創新高\n家數", g: (x) => x.high12 },
];
const revCols = [
  nameCol, { h: "類股", l: 1, xs: 1, g: (x) => x.ind },
  { h: "營收（億）", g: (x) => x.rev, f: (v) => N(v, 1) }, { h: "年增率%", g: (x) => x.yoy, f: yo, c: cls },
  { h: "月增率%", g: (x) => x.mom, f: yo, c: cls }, { h: "20日\n漲跌%", g: (x) => x.ret20, f: yo, c: cls },
];
const revAccCols = [...revCols.slice(0, 4), { h: "近3月\n年增率%", xs: 1, g: (x) => x.yoy3, f: yo, c: cls },
  { h: "年增率\n加速", g: (x) => x.accel, f: yo, c: cls }, revCols[5]];
</script>

<style scoped>
.head h1 { margin: 8px 0 4px; }
.head p { margin: 0 0 8px; }
/* 三大法人三個數字各自一欄；電腦上那一格窄的時候字小一點才放得下 */
.three { display: grid; grid-template-columns: repeat(3, auto); align-content: center; justify-content: space-between; gap: 2px 8px; }
.three .d { grid-column: 1 / -1; }
@media (min-width: 601px) and (max-width: 1100px) { .three .v { font-size: var(--fs-body); } .three .k { font-size: var(--fs-micro); } }
.todaycard { display: grid; gap: 4px; color: var(--text); text-decoration: none; margin: 4px 0 12px; }
.todaycard.has { border-color: color-mix(in srgb, var(--warn) 55%, transparent); }
.todaycard .todo-item { font-size: var(--fs-body); }
.todaycard .muted { font-size: var(--fs-small); }
</style>
