<template>
  <section v-if="job" class="card say" aria-labelledby="say-title">
    <h2 id="say-title" ref="title" tabindex="-1">{{ job.undo ? "要復原這一筆嗎？" : "用講的這些，要寫進去嗎？" }}</h2>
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
    <div v-if="job.banks" class="btns" role="group" :aria-label="fromText">
      <span>{{ fromText }}</span>
      <n-button v-for="b in job.banks" :key="b" :disabled="busy || !ready || talk.busy" @click="pick(b)">{{ b }}</n-button>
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
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { resetCaches } from "../api.js";
import { editing } from "../fields.js";
import { changeLines, dropIt, getWaiting, pickBank, said, sayIt, talk, writeIt } from "../say.js";

const EVERY = 20 * 1000, LOOK_FOR = 10 * 60 * 1000; // 打開或切回來之後看十分鐘，之後等下次切回來，不一直吵後端
const job = ref(null), minutes = ref(0), ready = ref(false), busy = ref(false), error = ref(""), done = ref(""), undoId = ref(null), title = ref(null);
const fromText = computed(() => (job.value?.way === "in" ? "錢進哪一家？" : "錢從哪一家扣？"));
let since = 0, until = 0, timer = 0, asked = 0, arm = 0, unsure = 0;

async function look() {
  if (busy.value) return;
  const mine = ++asked;
  let w;
  try { w = await getWaiting(); } catch { return; } // 讀不到就維持原樣，下次再看
  if (busy.value || mine !== asked) return; // 後來又問過一次：這份可能已經是舊的
  if (!w && job.value && unsure === job.value.id) { press(true); return; } // 剛才按了「寫進去」、回應斷在半路：再送一次問清楚，不會寫兩次
  if (!w) {
    if (job.value && Date.now() > until) undoId.value = null, done.value = "剛剛那一份過了時間，沒有寫。要記就再說一次。";
    job.value = null;
    return;
  }
  until = Date.now() + w.seconds * 1000;
  minutes.value = Math.max(1, Math.floor(w.seconds / 60));
  if (job.value?.id === w.id) return;
  // 突然跳出來會把下面的東西往下推，正要按別的可能會按到：先等一秒才能按
  ready.value = false; error.value = ""; done.value = ""; job.value = w; unsure = 0;
  clearTimeout(arm);
  arm = setTimeout(() => { ready.value = true; }, 1000);
  if (!editing.n) window.scrollTo({ top: 0 });
}

// 在輸入框講好了：馬上拿那一份，拿不到再試兩次（之後還有每 20 秒那一輪）
async function fetchNew() {
  since = Date.now();
  const was = job.value?.id;
  for (let n = 0; n < 3 && (!job.value || job.value.id === was); n += 1) {
    if (n) await new Promise((r) => { setTimeout(r, 1500); });
    await look();
  }
  if (!job.value || job.value.id === was) return;
  if (talk.error) talk.error = ""; // 回應斷了、其實準備好了
  await nextTick();
  title.value?.focus({ preventScroll: true }); // 報讀軟體接著唸這一份
}
// 選了錢從哪一家扣：同一份重新試算，換成新的一張。失敗的話原來那張和按鈕都還在
async function pick(bank) {
  busy.value = true; error.value = "";
  try { await pickBank(job.value.id, bank); } catch (e) { error.value = `${e.message}。${bank}沒有選到`; } finally { busy.value = false; }
  if (!error.value) await fetchNew();
}
// 剛寫好就發現記錯：準備一份復原，一樣要再按一次才算
async function undo() {
  await sayIt(`復原第 ${undoId.value} 筆`);
  if (talk.error) { done.value = talk.error; talk.error = ""; }
}
async function press(yes) {
  const { id, undo } = job.value;
  busy.value = true; error.value = "";
  try {
    if (yes) await writeIt(id); else await dropIt(id);
    job.value = null;
    done.value = !yes ? "好，沒有動。" : undo ? "復原好了。" : `寫好了，是第 ${id} 筆。`;
    undoId.value = yes && !undo ? id : null;
    said(yes);
    if (yes) { resetCaches(); window.dispatchEvent(new Event("api-fresh")); }
  } catch (e) {
    if (e.status >= 400 && e.status < 500) { job.value = null; undoId.value = null; done.value = e.message; } // 作廢、過期、數字又變了：後端說了沒寫
    else if (yes) unsure = id;
    if (job.value) error.value = yes ? `${e.message}。不確定有沒有寫到，再按一次就好，不會寫兩次。` : `${e.message}，再按一次。`;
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
.say h2:focus { outline: none; }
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
