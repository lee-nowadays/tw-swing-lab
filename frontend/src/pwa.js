// 加到主畫面用：註冊 service worker（public/sw.js）。離線、連不上時的提示在 App.vue 最上面那一行（以前是固定在最上面的橫條，會蓋住分頁）。
export function setupPwa() {
  if (!("serviceWorker" in navigator) || import.meta.env.DEV) return;
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
