// 返回時回到原本捲到的地方。資料還沒回來、頁面還很短時捲不下去，所以等夠長了才捲：最多等兩秒；他自己先捲、先按、或又換頁了就不搶
const HANDS = ["wheel", "touchstart", "mousedown", "keydown"];
export function whenTall(saved, win = window, max = 2000) {
  const page = win.document.documentElement, from = Date.now(), here = win.location.pathname;
  return new Promise((ok) => {
    let timer = 0;
    const stop = (v) => { clearInterval(timer); for (const e of HANDS) win.removeEventListener(e, mine, true); ok(v); };
    const mine = () => stop(false);
    const look = () => { if (win.location.pathname !== here) stop(false); else if (page.scrollHeight - win.innerHeight >= saved.top - 1) stop(saved); else if (Date.now() - from >= max) stop(false); };
    for (const e of HANDS) win.addEventListener(e, mine, { capture: true, passive: true });
    timer = setInterval(look, 50);
    look();
  });
}
