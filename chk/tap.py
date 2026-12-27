import sys, json, base64, hashlib, urllib.request, urllib.parse
from playwright.sync_api import sync_playwright
B = "http://localhost:18937"; V = sys.argv[1]
def reg():
    q = urllib.request.Request(B + "/oauth/register", json.dumps({"client_name": "c", "redirect_uris": ["https://client.example/cb"], "token_endpoint_auth_method": "none"}).encode(), {"content-type": "application/json"})
    cid = json.load(urllib.request.urlopen(q))["client_id"]; ch = base64.urlsafe_b64encode(hashlib.sha256(b"b" * 64).digest()).decode().rstrip("=")
    return B + "/authorize?" + urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": "https://client.example/cb", "code_challenge": ch, "code_challenge_method": "S256", "scope": "tsl", "state": "s", "resource": B + "/mcp"})
def end(p): p.wait_for_timeout(3500); return ("連上了" if "/cb?code=" in p.url else "沒連上", p.inner_text("body").replace("\n", " ")[:160])
G = lambda: urllib.request.urlopen(B + "/grants").read().decode()
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome")
    def go(name, act):
        c = b.new_context(); p = c.new_page(); p.goto(reg()); n = G(); p.fill("[name=password]", "alpha-old"); p.check("[value=holdings]"); act(p); print("TAP", V, "|", name, "|", *end(p), "| 授權", n, "→", G(), flush=True); c.close()
    btn = lambda p: p.locator("button[value=approve]")
    go("按一次", lambda p: btn(p).click(no_wait_after=True))
    go("連按兩下", lambda p: btn(p).dblclick(no_wait_after=True))
    def slow(p): btn(p).click(no_wait_after=True); p.wait_for_timeout(400); btn(p).click(no_wait_after=True, timeout=2000)
    go("隔 0.4 秒再按", slow)
    go("按 Enter 再按允許", lambda p: (p.press("[name=password]", "Enter", no_wait_after=True), p.wait_for_timeout(300), btn(p).click(no_wait_after=True, timeout=2000)))
    def old(p): urllib.request.urlopen(B + "/expire").read(); btn(p).click(no_wait_after=True)
    go("過期後按", old)
    def old2(p):
        old(p); p.wait_for_timeout(3000)
        if p.locator("[name=password]").count(): p.fill("[name=password]", "alpha-old"); btn(p).click(no_wait_after=True)
    go("過期後照畫面再來", old2)
