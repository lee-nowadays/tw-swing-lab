from twswing.web import etfthrough as et


def test_parse_shares_uses_issued_shares_or_capital():
    rows = [{"公司代號": "2330", "已發行普通股數或TDR原股發行股數": "25,932,733,242"},
            {"公司代號": "1101", "實收資本額": "75,000,000,000"}, {"公司代號": ""}]
    assert et.parse_shares(rows) == {"2330": 25932733242.0, "1101": 7500000000.0}


def test_estimate_0050_is_top_market_cap_common_stocks():
    closes = {"2330": 1000.0, "2317": 200.0, "0050": 90.0, "9105": 10.0, "1101": 30.0}
    shares = {"2330": 10.0, "2317": 10.0, "0050": 1e9, "9105": 1e9, "1101": 10.0}
    w = et.estimate_0050(closes, shares, n=2)
    assert [x["id"] for x in w] == ["2330", "2317"]  # ETF、存託憑證不算，只取前 n 檔
    assert abs(sum(x["w"] for x in w) - 1) < 1e-6 and w[0]["w"] > w[1]["w"]
    v = et.view(closes, {"at": "x", "shares": shares}, {"2330": "台積電"})
    assert v["etfs"]["00631L"]["leverage"] == 2.0 and v["etfs"]["0050"]["holdings"][0]["name"] == "台積電"
