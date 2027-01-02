<template>
  <section v-if="job" class="card say" aria-labelledby="say-title">
    <h2 id="say-title" ref="title" tabindex="-1">{{ job.undo ? "要復原這一筆嗎？" : "剛剛說的這些，要寫進去嗎？" }}</h2>
    <p v-if="note" class="was" role="status">{{ note }}</p>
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
    <div v-if="twice" class="btns" role="alert"><span class="error">{{ twice.text }}</span><n-button :disabled="busy || talk.busy" @click="pickAgain">沒有重複，再記一筆</n-button></div>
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
import { nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { resetCaches } from "../api.js";
import { editing } from "../fields.js";
import { changeLines, talk } from "../say.js";
import { sayCard } from "../saycard.js";

const EVERY = 20 * 1000, LOOK_FOR = 10 * 60 * 1000; // 打開或切回來之後看十分鐘，之後等下次切回來，不一直吵後端
const title = ref(null);
const { job, minutes, ready, busy, error, done, note, undoId, twice, fromText, look, fetchNew, pick, pickAgain, undo, press } = sayCard({
  onNew: () => { if (!editing.n) window.scrollTo({ top: 0 }); },
  onWrote: () => { resetCaches(); window.dispatchEvent(new Event("api-fresh")); },
});
let since = 0, timer = 0;

// 自己剛講的：拿到之後報讀軟體接著唸這一份
async function mine() {
  since = Date.now();
  if (!await fetchNew()) return;
  await nextTick();
  if (/^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName)) return; // 他已經在講下一句：不搶
  title.value?.focus({ preventScroll: true });
}
function wake() {
  if (document.visibilityState === "hidden") return;
  since = Date.now();
  look();
}
onMounted(() => {
  document.addEventListener("visibilitychange", wake);
  window.addEventListener("focus", wake);
  window.addEventListener("voice-ready", mine);
  timer = setInterval(() => { if (document.visibilityState !== "hidden" && (job.value || Date.now() - since < LOOK_FOR)) look(); }, EVERY);
  wake();
});
onBeforeUnmount(() => { clearInterval(timer); document.removeEventListener("visibilitychange", wake); window.removeEventListener("focus", wake); window.removeEventListener("voice-ready", mine); });
</script>

<style scoped>
.say h2:focus { outline: none; }
.say { border-color: var(--accent); }
.say p { margin: 4px 0 0; }
.say ul { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 12px; }
.say li { display: grid; gap: 2px; overflow-wrap: anywhere; }
.say .error { font-size: var(--fs-small); }
.say .btns .error { flex: 1 1 100%; }
.btns { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 14px; }
.said span { flex: 1; }
.said { display: flex; gap: 8px; align-items: center; justify-content: space-between; margin: 0 0 10px; padding: 8px 12px; border-radius: var(--r-inner);
  background: var(--card-2); font-size: var(--fs-small); }
.said .ok { flex: none; }
</style>
