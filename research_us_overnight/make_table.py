import json
d=json.load(open('research_us_overnight/out/main.json'));r=d['res'];L=d['luck']
nm={'E1 SPY 每晚':'每晚抱 SPY','E2 QQQ 每晚':'每晚抱 QQQ','E3 IWM 每晚':'每晚抱 IWM（小型股）','E4 SMH 每晚':'每晚抱 SMH（半導體）','E5 TQQQ 每晚':'每晚抱 TQQQ（三倍）','E6 QQQ 站上200日線|a':'QQQ 在 200 日線上才抱','E7 QQQ 跌的那天|a':'QQQ 前一天跌才抱','E8 VIX>20 抱QQQ|a':'VIX 超過 20 才抱 QQQ','S1 全部成分股':'標普 500 全部一起買','S2 隔夜慣性|a':'過去 20 晚隔夜最會漲','S3 強勢收高|a':'大漲、爆量、收最高','S4 60日新高爆量|a':'60 天新高加爆量','S5 急跌5%|a':'一天跌 5% 以上','S6 多頭股3日跌10%|a':'多頭股 3 天跌 10%','S7 波動最大|a':'波動最大','S8 20日最強|a':'20 天漲最多','ML 機器學習|a':'機器每晚挑 10 檔'}
print('| 買法 | 每筆漲多少（還沒扣成本） | 複委託 0.08% 每年 | 零手續費 每年：前段／後段 | 零手續費、滑價加大 後段每年 | 後段最多跌 | 後段勝率 | 後段最差一晚 | 運氣機率 |\n|---|---|---|---|---|---|---|---|---|')
for k,v in nm.items():
    f,b=r[k]['front'],r[k]['back']
    print(f"| {v} | {b['gross_trade_bps']/100:.3f}% | {b['E_main']['cagr']:.1f}% | {f['A_main']['cagr']:.1f}%／{b['A_main']['cagr']:.1f}% | {b['A_stress']['cagr']:.1f}% | {b['A_main']['mdd']:.0f}% | {b['A_main']['win']:.0f}% | {b['worst_night_port']:.1f}% | {L[k]['p_adj']*100:.1f}% |")
