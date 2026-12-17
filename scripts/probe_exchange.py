"""抓一次交易所公開資料，存成精簡的測試樣本（tests/fixtures/exchange/）。只在 probe workflow 用。"""

import json
import sys
import time
from pathlib import Path

import requests

OUT = Path("tests/fixtures/exchange")
HEADERS = {"User-Agent": "Mozilla/5.0 (tw-swing-lab probe)"}
KEEP = {"0050", "00631L", "2330", "2317", "2454", "6488", "5483", "3105", "8069", "1101"}

URLS = {
    "twse_quotes_rwd": "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&date={ymd}&type=ALLBUT0999",
    "_skip_twse_insti": "https://www.twse.com.tw/rwd/zh/fund/T86?response=json&date={ymd}&selectType=ALLBUT0999",
    "_skip_twse_exright": "https://www.twse.com.tw/rwd/zh/exRight/TWT49U?response=json&startDate={ex_start}&endDate={ex_end}",
    "tpex_quotes": "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?date={slash}&type=EW&id=&response=json",
    "tpex_quotes_old": "https://www.tpex.org.tw/web/stock/aftertrading/daily_close_quotes/stk_quote_result.php?l=zh-tw&d={roc}&o=json",
    "tpex_quotes_openapi": "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes",
    "twse_index_ohlc": "https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST?date={ymd}&response=json",
    "_skip_tpex_insti": "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date={slash}&id=&response=json",
    "_skip_tpex_exright": "https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate={ex_start_slash}&endDate={ex_end_slash}&id=&response=json",
    "_skip_twse_revenue": "https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
    "_skip_tpex_revenue": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O",
}


def trim(obj):
    """只留少數股票的列，其餘結構保留，方便寫測試。"""
    if isinstance(obj, list):
        if obj and isinstance(obj[0], list):
            keep = [r for r in obj if r and str(r[0]).strip() in KEEP]
            return (keep or obj[:5]) + ([] if keep else [])
        if obj and isinstance(obj[0], dict) and any("fields" in x or "data" in x for x in obj):
            return [trim(x) for x in obj]
        if obj and isinstance(obj[0], dict):
            keep = [r for r in obj if any(str(v).strip() in KEEP for v in list(r.values())[:3])]
            return keep[:20] or obj[:5]
        return [trim(x) for x in obj]
    if isinstance(obj, dict):
        return {k: trim(v) for k, v in obj.items()}
    return obj


def main(day: str, ex_start: str, ex_end: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    y, m, d = day.split("-")
    fmt = {
        "ymd": f"{y}{m}{d}",
        "slash": f"{y}/{m}/{d}",
        "roc": f"{int(y) - 1911}/{m}/{d}",
        "ex_start": ex_start.replace("-", ""),
        "ex_end": ex_end.replace("-", ""),
        "ex_start_slash": ex_start.replace("-", "/"),
        "ex_end_slash": ex_end.replace("-", "/"),
    }
    summary = {}
    for name, url in URLS.items():
        if name.startswith("_skip"):
            continue
        u = url.format(**fmt)
        try:
            r = requests.get(u, headers=HEADERS, timeout=60)
            info = {"url": u, "status": r.status_code, "bytes": len(r.content)}
            try:
                data = r.json()
                (OUT / f"{name}.json").write_text(json.dumps(trim(data), ensure_ascii=False, indent=1))
            except ValueError:
                info["text"] = r.text[:500]
        except requests.RequestException as exc:
            info = {"url": u, "error": str(exc)}
        summary[name] = info
        print(name, info, flush=True)
        time.sleep(4)
    (OUT / "_summary2.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
