// 圖表和數字底下的說明小字：預設收起來，按「說明」才打開（使用者 12/22：這種小標不重要）；記在這台裝置
import { reactive, watch } from "vue";

let saved = false;
try { saved = localStorage.getItem("show_why") === "1"; } catch { /* 讀不到就預設收起 */ }
export const explain = reactive({ on: saved });
watch(() => explain.on, (v) => { try { localStorage.setItem("show_why", v ? "1" : "0"); } catch { /* 略過 */ } });
