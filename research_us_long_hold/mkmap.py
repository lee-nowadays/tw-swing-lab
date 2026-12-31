"""把『某天的成分股代號』對到『公司（entity）』和 SEC CIK。輸出 map.csv：ticker,from,to,ent,ciks,ysyms,fate。
只用公司身分（改名、換控股公司、被併、破產），不用任何報酬。fate：A 被併／下市拿錢、B 破產或歸零、L 還在交易。"""
import pandas as pd
m = pd.read_csv('out/members_2010.csv', keep_default_na=False); w = pd.read_csv('out/wiki_now.csv', keep_default_na=False)
s = pd.read_csv('out/sec_names.csv.gz'); s['N'] = s.name.str.upper().str.replace(r"[.,]", "", regex=True)
END = m['last'].max(); now = dict(zip(w.Symbol, w.CIK)); old = {l.split('|')[0]: l.strip().split('|') for l in open('names_old.txt')}
C = {  # 查名字查到多家時，人工指定（前任 CIK 在前）
 'ACT':[884629,1578845],'WPI':[884629,1578845],'AES':[874761],'AIV':[922864],'ALTR':[768251],'ANDV':[50104],'TSO':[50104],'ANR':[1301063],'BHI':[808362,1701605],'BHGE':[808362,1701605],
 'BK':[1390777],'CCE':[804055,1491675],'CPB':[16732],'CTL':[18926],'LUMN':[18926],'CTLT':[1596783],'CZR':[1590895],'DRE':[783280],'DTV':[944868,1465112],'ENDP':[1100962,1593034],'ESRX':[885721,1532063],
 'EVHC':[1578318,1678531],'FTI':[1135152,1681459],'GCI':[39899],'TGNA':[39899],'GGP':[895648,1496048],'HFC':[48039,1915657],'HNZ':[46640],'HOG':[793952],'HOT':[316206],'IGT':[353944],'INFO':[1316360,1598014],'JCP':[1166126],
 'JNPR':[1043604],'KSU':[54480],'LVLT':[794323],'MHFI':[64040],'MHP':[64040],'MTCH':[891103],'MYL':[69499,1623613,1792044],'NAVI':[1593538],'NBR':[1163739],'NE':[1458891],'NLSN':[1492633],'PCL':[849213],
 'PCS':[1283699],'PRGO':[820096,1585364],'PX':[884905,1707925],'RE':[1095073],'RIG':[1451505],'SAI':[1336920],'SBNY':[],'FRC':[],'SLG':[1040971],'WAG':[104207,1618921],'WBA':[104207,1618921],'WFR':[945436],'WIN':[1282266],
 'WRK':[1636023,1732845],'XRX':[108772,1770450],'YHOO':[1011006],'ZMH':[1136869],'CBS':[813828,2041610],'VIAC':[813828,2041610],'PARA':[813828,2041610],'PSKY':[813828,2041610],'WBD':[1437107],'DISCA':[1437107],'DISCK':[1437107],
 'TFCF':[1308161],'TFCFA':[1308161],'CSC':[23082,1688568],'DXC':[23082,1688568],'BBBY':[886158],'WYN':[1361658],'LLL':[1056239,1039101],
 'GOOG':[1288776,1652044],'GOOGL':[1288776,1652044],'APA':[6769,1841666],'BLK':[1364742,2012383],'AVGO':[1441634,1649338,1730168],'CI':[701221,1739940],'XOM':[34088,2115436],'ICE':[1174746,1571949],'MDT':[64670,1613103],
 'STE':[1624899,1757898],'DIS':[1001039,1744489],'ETN':[31277,1551182],'LIN':[884905,1707925],'VTRS':[69499,1623613,1792044],'DWDP':[29915,1666700],'PNR':[77360],'CPAY':None}
SPLIT = {  # 同一個代號先後是不同公司：(到哪天, CIK, 結局)
 'CEG':[('2012-12-31',[1004440],'A'),('9',[1868275],'L')],'DELL':[('2014-12-31',[826083],'A'),('9',[1571996],'L')],'SNDK':[('2017-12-31',[1000180],'A'),('9',[2023554],'L')],
 'DD':[('2017-08-31',[30554],'A'),('9',[29915,1666700],'L')],'DOW':[('2017-08-31',[29915,1666700],'L'),('9',[1751788],'L')],'IR':[('2020-03-01',[1466258],'L'),('9',[1699150],'L')],
 'JCI':[('2016-09-05',[53669],'A'),('9',[833444],'L')],'CB':[('2016-01-14',[20171],'A'),('9',[896159],'L')],'AGN':[('2015-04-15',[850693],'A'),('9',[884629,1578845],'A')],
 'FOXA':[('2019-03-18',[1308161],'A'),('9',[1754301],'L')],'FOX':[('2019-03-18',[1308161],'A'),('9',[1754301],'L')],'NWSA':[('2013-06-27',[1308161],'A'),('9',[1564708],'L')],'NWS':[('2013-06-27',[1308161],'A'),('9',[1564708],'L')],
 'Q':[('2015-01-01',[1037949],'A'),('9',[2058873],'L')],'CHK':[('9',[895126],'B')],'EXE':[('9',[895126],'L')],'CZR':[('9',[1590895],'L')]}
B = set('ANR BBBY BIG BTU CHK DF DNR DO ENDP ESV FRC FTR JCP MNK NE RSH SBNY SHLD SIVB WFR WIN'.split())
Y = {'BRK.B':'BRK-B'}
rows = []
for t, a, b in m.values:
    if b < '2011-06': continue
    if t in SPLIT:
        lo = a
        for hi, c, f in SPLIT[t]:
            hi2 = min(b, hi)
            if lo <= hi2: rows.append((t, lo, hi2, c, f))
            lo = max(a, (pd.Timestamp(hi) + pd.Timedelta(days=1)).strftime('%Y-%m-%d')) if hi != '9' else lo
        continue
    if C.get(t) is not None: c = C[t]
    elif t in now: c = [int(now[t])]
    else:
        ks = [k.upper().replace('.', '').replace(',', '') for k in old[t][1].split(';')]
        c = [int(x) for x in s[s.N.apply(lambda n: any(n.startswith(k) for k in ks))].cik]
        assert len(c) == 1, (t, c)
    if t == 'AA': b = '2016-10-31'
    rows.append((t, a, b, c, 'B' if t in B else 'A' if t in old and old[t][2] == 'A' else 'L'))
o = pd.DataFrame(rows, columns=['ticker', 'from', 'to', 'cl', 'fate'])
o['ent'] = [f"C{c[-1]}" + ('old' if t == 'CHK' else '') if c else f"T{t}" for t, c in zip(o.ticker, o.cl)]
o['ciks'] = [' '.join(map(str, c)) for c in o.cl]; o = o.drop(columns='cl')
bad = o.groupby('ent').ciks.nunique(); print('同一公司 CIK 串不同:', bad[bad > 1].to_dict())
for e in bad[bad > 1].index: print(o[o.ent == e].to_string(header=False))
g = o.groupby('ent').ticker.agg(lambda x: ' '.join(sorted(set(x)))); print('一家多代號', len(g[g.str.contains(' ')])); print('; '.join(g[g.str.contains(' ')]))
# 檢查後修正：中途離開又回來的公司，用多段區間（members_iv.csv），不能當成一直都在
iv = pd.read_csv('check/members_iv.csv', keep_default_na=False, dtype=str); z = []
for r in o.itertuples(index=False):
    later = o[(o.ticker == r.ticker) & (o['from'] > r[1])]['from'].min()
    for a, b in iv[iv.ticker == r.ticker][['from', 'to']].values:
        lo = max(a, r[1]); hi = b
        if isinstance(later, str): hi = min(hi, (pd.Timestamp(later) - pd.Timedelta(days=1)).strftime('%Y-%m-%d'))
        if lo <= hi: z.append(r._replace(**{'_1': lo, 'to': hi}))
o = pd.DataFrame([tuple(x) for x in z], columns=o.columns)
o.to_csv('map.csv', index=False); print(len(o), o.ent.nunique(), o.fate.value_counts().to_dict())
