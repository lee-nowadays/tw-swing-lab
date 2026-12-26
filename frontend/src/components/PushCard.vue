<template>
  <!-- 上面：還沒開、也沒按過「不用」時問一次。下面：一行開關，隨時可以開或關。 -->
  <div v-if="placement === 'top' ? showTop : true" class="card push" :class="placement">
    <div class="row">
      <div>
        <strong>手機通知</strong>
        <span v-if="placement === 'bottom' && on" class="muted">：{{ pushState.sure ? "這台裝置已開啟" : "這台裝置開過，還沒跟網站確認" }}</span>
        <p v-if="placement === 'top' || !on" class="muted">台股大盤強弱、ETF 換檔規則或 QQQ 規則有變的那天，傳一則通知給你；沒變就不吵你。用講的記帳，也靠它叫你來按。</p>
      </div>
      <span class="btns">
        <n-button v-if="can.ok && !on" type="primary" size="small" :loading="busy" @click="turnOn">開啟</n-button>
        <n-button v-else-if="can.ok && on" size="small" :loading="busy" @click="turnOff">關閉</n-button>
        <n-button v-if="placement === 'top'" size="small" quaternary @click="dismiss">不用</n-button>
      </span>
    </div>
    <p v-if="!can.ok" class="muted">{{ can.why }}</p>
    <p v-if="msg" class="muted">{{ msg }}</p>
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import { computed, onMounted, ref } from "vue";
import { disable, enable, pushState, support, sync } from "../push.js";

const props = defineProps({ placement: { type: String, default: "bottom" } });
const HIDE = "push_prompt_hidden";
const can = ref(support());
const on = computed({ get: () => pushState.on, set: (v) => { pushState.on = v; } });
const busy = ref(false);
const msg = ref("");
const checked = computed(() => pushState.checked);
const hidden = ref(false);
try { hidden.value = localStorage.getItem(HIDE) === "1"; } catch { /* 略過 */ }
const showTop = computed(() => checked.value && !on.value && !hidden.value && (can.value.ok || /加入主畫面/.test(can.value.why)));

onMounted(async () => {
  if (pushState.checked && (pushState.sure || !pushState.on)) return;
  if (can.value.ok) {
    try { await sync(); } catch { /* 還沒註冊好 */ }
  }
  pushState.checked = true;
});

function dismiss() {
  hidden.value = true;
  try { localStorage.setItem(HIDE, "1"); } catch { /* 略過 */ }
}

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
.push .btns { display: flex; gap: 6px; flex-shrink: 0; }
.push p { margin: 4px 0 0; }
.push.bottom { padding-top: 10px; padding-bottom: 10px; }
</style>
