<template>
  <section v-if="job" class="card say" aria-labelledby="say-title">
    <h2 id="say-title">{{ job.undo ? "要復原這一筆嗎？" : "用講的這一份，要寫進去嗎？" }}</h2>
    <p class="muted">還沒寫。{{ minutes }} 分鐘內有效。不是你講的，就按「不要」。</p>
    <ul>
      <li v-for="(x, i) in job.changes" :key="i">
        <strong>{{ x.what }}</strong>
        <span v-for="l in changeLines(x)" :key="l.label" class="num">{{ l.label }}
          <template v-if="l.same">{{ l.to }}（不變）</template>
          <template v-else><template v-if="l.from">{{ l.from }} → </template><b>{{ l.to }}</b></template>
        </span>
        <span v-for="w in x.warnings" :key="w" class="error">{{ w }}</span>
      </li>
    </ul>
    <p v-if="job.no_cash" class="error">這一份沒有改現金。買賣的錢從哪一家進出，要記得一起改，不然淨資產會不對。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="btns">
      <n-button type="primary" :loading="busy" :disabled="!ready" @click="press(true)">{{ job.undo ? "復原" : "寫進去" }}</n-button>
      <n-button :disabled="busy || !ready" @click="press(false)">不要</n-button>
    </div>
  </section>
  <p v-else-if="done" class="said" role="status">{{ done }}<button type="button" class="ok" @click="done = ''">知道了</button></p>
</template>

<script setup>
import { NButton } from "naive-ui";
import { onBeforeUnmount, onMounted, ref } from "vue";
import { resetCaches } from "../api.js";
import { editing } from "../fields.js";
import { moneyRev } from "../moneystore.js";
import { changeLines, dropIt, getWaiting, writeIt } from "../say.js";

const EVERY = 20 * 1000, LOOK_FOR = 10 * 60 * 1000; // 打開或切回來之後看十分鐘，之後等下次切回來，不一直吵後端
const job = ref(null), minutes = ref(0), ready = ref(false), busy = ref(false), error = ref(""), done = ref("");
let since = 0, until = 0, timer = 0;

async function look() {
  if (busy.value) return;
  let w;
  try { w = await getWaiting(); } catch { return; } // 讀不到就維持原樣，下次再看
  if (busy.value) return;
  if (!w) {
    if (job.value && Date.now() > until) done.value = "剛剛那一份過了時間，沒有寫。要記就跟 Claude 再說一次。";
    job.value = null;
    return;
  }
  until = Date.now() + w.seconds * 1000;
  minutes.value = Math.max(1, Math.floor(w.seconds / 60));
  if (job.value?.id === w.id) return;
  // 突然跳出來會把下面的東西往下推，正要按別的可能會按到：先等一秒才能按
  ready.value = false; error.value = ""; done.value = ""; job.value = w;
  setTimeout(() => { ready.value = true; }, 1000);
  if (!editing.n) window.scrollTo({ top: 0 });
}

async function press(yes) {
  const { id, undo } = job.value;
  busy.value = true; error.value = "";
  try {
    if (yes) await writeIt(id); else await dropIt(id);
    job.value = null;
    done.value = !yes ? "好，沒有動。" : undo ? "復原好了。" : `寫好了，是第 ${id} 筆。記錯了就跟 Claude 說「復原第 ${id} 筆」。`;
    if (yes) { resetCaches(); moneyRev.n += 1; window.dispatchEvent(new Event("api-fresh")); }
  } catch (e) {
    if (e.status >= 400 && e.status < 500) { job.value = null; done.value = e.message; } // 作廢、過期、數字又變了：後端說了沒寫
    else error.value = yes ? `${e.message}。不確定有沒有寫到，再按一次就好，不會寫兩次。` : `${e.message}，再按一次。`;
  } finally { busy.value = false; }
}

function wake() {
  if (document.visibilityState === "hidden") return;
  since = Date.now();
  look();
}
onMounted(() => {
  document.addEventListener("visibilitychange", wake);
  window.addEventListener("focus", wake);
  timer = setInterval(() => { if (document.visibilityState !== "hidden" && (job.value || Date.now() - since < LOOK_FOR)) look(); }, EVERY);
  wake();
});
onBeforeUnmount(() => { clearInterval(timer); document.removeEventListener("visibilitychange", wake); window.removeEventListener("focus", wake); });
</script>

<style scoped>
.say { border-color: var(--accent); }
.say p { margin: 4px 0 0; }
.say ul { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 12px; }
.say li { display: grid; gap: 2px; overflow-wrap: anywhere; }
.say .error { font-size: var(--fs-small); }
.btns { display: flex; gap: 8px; margin-top: 14px; }
.said { display: flex; gap: 8px; align-items: center; justify-content: space-between; margin: 0 0 10px; padding: 8px 12px; border-radius: var(--r-inner);
  background: var(--card-2); font-size: var(--fs-small); }
.said .ok { flex: none; }
</style>
