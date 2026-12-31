"""只看資料來源通不通、欄位長怎樣。User-Agent 用通用的程式名稱，不放任何個人聯絡方式。"""
import io, json, re, sys, time, zipfile, requests
S = requests.Session(); S.headers["User-Agent"] = "long-hold-research/1.0"
U = {
 "sec_fsds_page": "https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets",
 "sec_fsds_zip": "https://www.sec.gov/files/dera/data/financial-statement-data-sets/2012q1.zip",
 "sec_13f_page": "https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets",
 "sec_facts": "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json",
 "french": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html",
 "french_op": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/Portfolios_Formed_on_OP_CSV.zip",
 "fred": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXTAUS",
 "wiki": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
}
for k, u in U.items():
    try:
        r = S.get(u, timeout=90); print("##", k, r.status_code, len(r.content), r.headers.get("content-type"))
        if r.status_code != 200: print(re.sub(r"<[^>]+>|\s+", " ", r.text)[:600])
        elif k.endswith("page"): print([h for h in re.findall(r'href="([^"]+\.zip)"', r.text)])
        elif k == "sec_fsds_zip":
            z = zipfile.ZipFile(io.BytesIO(r.content))
            for n in z.namelist():
                print(n, z.getinfo(n).file_size)
                if n.endswith(".txt"): print(z.open(n).read(900).decode("latin1"))
        elif k == "french_op":
            z = zipfile.ZipFile(io.BytesIO(r.content)); t = z.read(z.namelist()[0]).decode("latin1"); print(t[:1500])
        elif k in("fred",): print(r.text[:200], r.text[-100:])
    except Exception as e: print("##", k, type(e).__name__, str(e)[:200])
    time.sleep(1)
