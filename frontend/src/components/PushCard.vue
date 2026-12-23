<template>
  <div class="card push">
    <div class="row">
      <div>
        <strong>手機通知</strong>
        <p class="muted">台股燈號、ETF 換檔規則或 QQQ 規則有變的那天，傳一則通知給你；沒變就不吵你。</p>
      </div>
      <n-button v-if="can.ok && !on" type="primary" :loading="busy" @click="turnOn">開啟</n-button>
      <n-button v-else-if="can.ok && on" :loading="busy" @click="turnOff">關閉</n-button>
    </div>
    <p v-if="!can.ok" class="muted">{{ can.why }}</p>
    <p v-else-if="on" class="muted">這台裝置已開啟通知。</p>
    <p v-if="msg" class="muted">{{ msg }}</p>
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import { onMounted, ref } from "vue";
import { current, disable, enable, support } from "../push.js";

const can = ref(support());
const on = ref(false);
const busy = ref(false);
const msg = ref("");

onMounted(async () => {
  if (!can.value.ok) return;
  try { on.value = !!(await current()); } catch { /* 還沒註冊好 */ }
});

async function turnOn() {
  busy.value = true; msg.value = "";
  try { await enable(); on.value = true; msg.value = "開好了，剛剛傳了一則試試看。"; }
  catch (e) { msg.value = `沒開成：${e.message}`; }
  finally { busy.value = false; }
}

async function turnOff() {
  busy.value = true; msg.value = "";
  try { await disable(); on.value = false; msg.value = "這台裝置不再收到通知。"; }
  catch (e) { msg.value = `沒關成：${e.message}`; }
  finally { busy.value = false; }
}
</script>

<style scoped>
.push .row { display: flex; gap: 12px; align-items: flex-start; justify-content: space-between; }
.push p { margin: 4px 0 0; }
</style>
