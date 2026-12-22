// 加到主畫面用：註冊 service worker（public/sw.js），沒網路時在畫面上方提示「顯示的是上次的資料」。
// 只用 DOM，不動各頁元件，網站其他部分改版也不受影響。
export function setupPwa() {
  if (!("serviceWorker" in navigator) || import.meta.env.DEV) return;
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });

  const bar = document.createElement("div");
  bar.textContent = "離線中，顯示的是上次的資料，不能改持倉";
  bar.setAttribute("role", "status");
  bar.style.cssText = [
    "position:fixed", "left:0", "right:0", "top:0", "z-index:1000", "display:none",
    "padding:calc(env(safe-area-inset-top) + 6px) 12px 6px", "text-align:center", "font-size:13px",
    "background:#b45309", "color:#fff",
  ].join(";");
  const show = () => { bar.style.display = navigator.onLine ? "none" : "block"; };
  window.addEventListener("online", show);
  window.addEventListener("offline", show);
  document.body.appendChild(bar); // main.js 是 module，跑到這裡時 body 已經在了
  show();
}
