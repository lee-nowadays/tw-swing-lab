<!-- 找一檔股票：打代號或名稱，下面直接列出來點（手機鍵盤開著也看得到，不用彈出的選單）。
     只會交出查得到的那檔，或問過一次的新代號；找不到就說找不到，不猜 -->
<template>
  <form class="f" data-first @submit.prevent="enter">
    <span :class="{ bad }">{{ label }}{{ bad ? `：${bad}` : "" }}</span>
    <NInput :value="modelValue" placeholder="代號或名稱" :status="bad ? 'error' : undefined" clearable
      :input-props="{ 'aria-label': label, autocomplete: 'off', autocapitalize: 'off', spellcheck: false, enterkeyhint: 'search' }" @update:value="typed" />
  </form>
  <div v-if="modelValue" class="picks one" aria-live="polite">
    <button v-for="s in items" :key="s.stock_id" type="button" class="pick" @click="choose(s)"><b>{{ s.stock_id }}</b><span>{{ s.name }}・{{ hint(s) }}</span></button>
    <template v-if="looked && !items.length">
      <NButton v-if="codeLike(modelValue)" :loading="busy" @click="enter">用代號 {{ codeLike(modelValue) }}</NButton>
      <p v-else class="warn">找不到這檔</p>
    </template>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from "vue";
import { NButton, NInput, useDialog } from "naive-ui";
import { api, price } from "../../api.js";
import { ask } from "../../ask.js";
import { isUs, sharesText } from "../../holdings.js";
import { codeLike, keepMatching, resolveStock } from "../../stocks.js";

const props = defineProps({ modelValue: { type: String, default: "" }, label: { type: String, default: "股票" }, held: { type: Function, required: true } });
const emit = defineEmits(["update:modelValue", "pick"]);
const dialog = useDialog();
const items = ref([]), looked = ref(false), bad = ref(""), busy = ref(false);
const hint = (s) => { const h = props.held(s); return h ? `已經有 ${sharesText(h.shares)}` : s.close == null ? "沒有收盤價" : `收盤 ${isUs(s.stock_id) ? "US$" : "NT$"}${price(s.close)}`; };

let timer, seq = 0;
function typed(v) { emit("update:modelValue", v.trimStart()); look(v, 200); }
function look(v, wait) {
  const q = v.normalize("NFKC").trim(), my = ++seq;
  clearTimeout(timer);
  bad.value = "";
  looked.value = false;
  items.value = q ? keepMatching(items.value, q) : [];
  if (!q) return;
  timer = setTimeout(async () => {
    try {
      const r = await api.get(`/stocks?q=${encodeURIComponent(q)}`);
      if (my === seq) { items.value = r.slice(0, 8); looked.value = true; }
    } catch (e) { if (my === seq) bad.value = e.message; }
  }, wait);
}
onMounted(() => look(props.modelValue, 0)); // 換頁回來：打過的字還在，再找一次
onBeforeUnmount(() => { seq += 1; clearTimeout(timer); });

// 沒有收盤價的四碼個股多半是同名的舊代號（已下市），問一次。打的就是那個代號、或已經登記過的不問
async function choose(s) {
  const old = !props.held(s) && s.close == null && /^[1-9]\d{3}$/.test(s.stock_id) && codeLike(props.modelValue) !== s.stock_id;
  if (old && !(await ask(dialog, `${s.stock_id} ${s.name} 沒有收盤價，可能已經下市。`, { yes: "就是這檔", no: "回去改" }))) return;
  emit("pick", s);
}
async function enter() {
  if (busy.value) return;
  const text = props.modelValue.trim();
  if (!text) { bad.value = "要填"; return; }
  busy.value = true;
  try {
    const s = await resolveStock(text), code = codeLike(text);
    if (s) await choose(s);
    else if (items.value.length === 1) await choose(items.value[0]);
    else if (items.value.length) bad.value = "從下面點一檔";
    else if (!code) bad.value = "找不到這檔";
    else if (await ask(dialog, `資料庫裡還沒有 ${code}。代號沒打錯的話可以先加，有收盤價就會顯示。`, { yes: "沒打錯", no: "回去改" })) emit("pick", { stock_id: code, name: "", close: null });
  } catch (e) { bad.value = e.message; }
  busy.value = false;
}
</script>
