// 開著的面板（components/holdings/Sheet.vue，最後一個在最上面），和手機的「返回」怎麼關它們。
// 每開一個，瀏覽紀錄多放一格（網址一樣，sheet＝第幾層）：按返回只退掉那一格，關最上面那個，不會離開這一頁。
// 用 ✕ 關的，那一格也要收回來，不然下一次返回看起來沒反應。
export const sheets = []; // { el, close }

let sync = () => {};
export const sheetsChanged = () => sync(); // 開了、關了都叫一次

// 最上面的確認視窗的 ✕（ask.js，當成按「取消」）。正在收起來的那一個不算，不然連按兩次會少退一次
const shut = new WeakSet();
function dialogClose(doc) {
  const x = [...doc.querySelectorAll(".n-dialog__close")].filter((b) => !shut.has(b)).at(-1);
  return x && (() => { shut.add(x); x.click(); });
}

// main.js 在 createRouter 之後馬上叫（要比 vue-router 自己先聽到返回）
export function backClosesSheets(router, win = window) {
  const history = router.options.history, layer = () => win.history.state?.sheet || 0;
  let delta = 0, heard = false, moving = 0, timer = 0;
  // 多出來的格數要等於開著的面板：少了就補，多了就退。從面板點去別頁再返回、重新整理，留下的空格也在這裡收掉。
  // 等一下才做：關一個馬上開另一個（看一檔 → 記一筆）就不用退了又補
  sync = () => { clearTimeout(timer); timer = setTimeout(settle); };
  function settle() {
    if (moving) return;
    const have = layer(), want = sheets.length;
    if (have > want) { wait(); history.go(want - have, false); return; }
    for (let n = have + 1; n <= want; n += 1) history.push(history.location, { sheet: n });
  }
  // 瀏覽器退回、往前都要一下子才到，到了才能再動；沒等到就不等了，不能卡住
  function wait() { clearTimeout(moving); moving = setTimeout(arrived, 800); }
  function arrived() { clearTimeout(moving); moving = 0; sync(); }
  win.addEventListener("popstate", () => { if (!heard && moving) arrived(); heard = false; });

  history.listen((to, from, info) => { delta = info.delta; heard = true; }); // 只有人按的才聽得到，自己 go(n, false) 的不會
  router.beforeEach(async (to, from) => {
    const d = delta, same = to.fullPath === from.fullPath;
    delta = 0;
    if (d >= 0 || (d < -1 && !same)) return true; // 不是按返回；一次退好幾頁是他自己選的
    const cancel = dialogClose(win.document), top = sheets.at(-1);
    if (!cancel && !top) return true;
    if (cancel) cancel();
    else {
      top.close(); // 表單打到一半的，那一頁會先問，面板還開著
      await new Promise((ok) => { setTimeout(ok); });
      if (same && !sheets.includes(top)) return true; // 關掉了，那一格剛好也退掉了
    }
    wait(); // 留在這一頁：vue-router 會自己往前走回來
    return false;
  });
  router.afterEach(() => sync());
}
