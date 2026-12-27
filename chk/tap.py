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
    def tap(p, *gaps):
        x = btn(p).bounding_box(); at = (x["x"] + 20, x["y"] + 10); p.mouse.click(*at)
        for g in gaps: p.wait_for_timeout(g); p.mouse.click(*at)
    go("按一次", lambda p: btn(p).click(no_wait_after=True))
    go("連按兩下", lambda p: btn(p).dblclick(no_wait_after=True))
    for g in (100, 400, 800): go(f"隔 {g} 毫秒再按", lambda p: tap(p, g))
    go("連按三下", lambda p: tap(p, 300, 300))
    def enter(p):
        x = btn(p).bounding_box(); p.focus("[name=password]"); p.keyboard.press("Enter"); p.wait_for_timeout(300); p.mouse.click(x["x"] + 20, x["y"] + 10)
    go("按 Enter 再按允許", enter)
    def old(p): urllib.request.urlopen(B + "/expire").read(); btn(p).click(no_wait_after=True)
    go("過期後按", old)
    def old2(p):
        old(p); p.wait_for_timeout(3000)
        if p.locator("[name=password]").count(): p.fill("[name=password]", "alpha-old"); btn(p).click(no_wait_after=True)
    go("過期後照畫面再來", old2)
