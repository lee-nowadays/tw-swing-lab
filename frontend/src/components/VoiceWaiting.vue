<template>
  <section v-if="job" class="card say" aria-labelledby="say-title">
    <h2 id="say-title">{{ job.undo ? "要復原這一筆嗎？" : "用講的這些，要寫進去嗎？" }}</h2>
    <p class="muted">{{ minutes }} 分鐘內有效</p>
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
    <div v-if="talk.id === job.id && talk.banks.length" class="btns" role="group" :aria-label="fromText">
      <span>{{ fromText }}</span>
      <n-button v-for="b in talk.banks" :key="b.bank" :disabled="busy || talk.busy" @click="sayIt('', b)">{{ b.bank }}</n-button>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="btns">
      <n-button type="primary" :loading="busy" :disabled="!ready || talk.busy" @click="press(true)">{{ job.undo ? "復原" : "寫進去" }}</n-button>
      <n-button :disabled="busy || !ready || talk.busy" @click="press(false)">不要</n-button>
    </div>
  </section>
  <p v-else-if="done" class="said" role="status"><span>{{ done }}</span><button v-if="undoId" type="button" class="ok" :disabled="talk.busy" @click="undo">復原</button><button type="button" class="ok" @click="done = ''">知道了</button></p>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { resetCaches } from "../api.js";
import { editing } from "../fields.js";
import { changeLines, dropIt, getWaiting, said, sayIt, talk, writeIt } from "../say.js";

const EVERY = 20 * 1000, LOOK_FOR = 10 * 60 * 1000; // 打開或切回來之後看十分鐘，之後等下次切回來，不一直吵後端
const job = ref(null), minutes = ref(0), ready = ref(false), busy = ref(false), error = ref(""), done = ref(""), undoId = ref(null);
const fromText = computed(() => (talk.way === "in" ? "錢進哪一家？" : "錢從哪一家扣？"));
let since = 0, until = 0, timer = 0, asked = 0;

async function look() {
  if (busy.value) return;
  const mine = ++asked;
  let w;
  try { w = await getWaiting(); } catch { return; } // 讀不到就維持原樣，下次再看
  if (busy.value || mine !== asked) return; // 後來又問過一次：這份可能已經是舊的
  if (!w) {
    if (job.value && Date.now() > until) undoId.value = null, done.value = "剛剛那一份過了時間，沒有寫。要記就再說一次。";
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

// 在輸入框講好了：馬上拿那一份，拿不到再試兩次（之後還有每 20 秒那一輪）
async function fetchNew() {
  for (let n = 0; n < 3 && job.value?.id !== talk.id; n += 1) {
    if (n) await new Promise((r) => { setTimeout(r, 1500); });
    await look();
  }
}
// 剛寫好就發現記錯：準備一份復原，一樣要再按一次才算
async function undo() {
  await sayIt(`復原第 ${undoId.value} 筆`);
  if (talk.error) { done.value = talk.error; undoId.value = null; talk.error = ""; }
}
async function press(yes) {
  const { id, undo } = job.value;
  busy.value = true; error.value = "";
  try {
    if (yes) await writeIt(id); else await dropIt(id);
    job.value = null;
    done.value = !yes ? "好，沒有動。" : undo ? "復原好了。" : `寫好了，是第 ${id} 筆。`;
    undoId.value = yes && !undo ? id : null;
    said(id, yes);
    if (yes) { resetCaches(); window.dispatchEvent(new Event("api-fresh")); }
  } catch (e) {
    if (e.status >= 400 && e.status < 500) { job.value = null; undoId.value = null; done.value = e.message; } // 作廢、過期、數字又變了：後端說了沒寫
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
  window.addEventListener("voice-ready", fetchNew);
  timer = setInterval(() => { if (document.visibilityState !== "hidden" && (job.value || Date.now() - since < LOOK_FOR)) look(); }, EVERY);
  wake();
});
onBeforeUnmount(() => { clearInterval(timer); document.removeEventListener("visibilitychange", wake); window.removeEventListener("focus", wake); window.removeEventListener("voice-ready", fetchNew); });
</script>

<style scoped>
.say { border-color: var(--accent); }
.say p { margin: 4px 0 0; }
.say ul { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 12px; }
.say li { display: grid; gap: 2px; overflow-wrap: anywhere; }
.say .error { font-size: var(--fs-small); }
.btns { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 14px; }
.said span { flex: 1; }
.said { display: flex; gap: 8px; align-items: center; justify-content: space-between; margin: 0 0 10px; padding: 8px 12px; border-radius: var(--r-inner);
  background: var(--card-2); font-size: var(--fs-small); }
.said .ok { flex: none; }
</style>
