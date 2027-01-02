<!-- 日期欄：可以直接打（20251224），也可以按月曆選（使用者 12/24：日期卡手；以前只能一個月一個月翻）。
     值是 yyyy-MM-dd；空白是 null；看不懂或在今天之後是 ""，用的地方看到 "" 就不要存。 -->
<template>
  <div class="f" v-bind="enter" @keydown.esc="esc">
    <!-- 錯誤寫在標題那一行：不多一行字，按「存」的時候按鈕才不會往下跑、按不到 -->
    <span :class="{ bad: bad || (!modelValue && must) }">{{ label }}{{ bad ? "：格式不對，或在今天之後" : !modelValue && must ? `：${must}` : "" }}</span>
    <!-- 常用的幾個日期，按了直接填 -->
    <span v-if="days.length" class="chips"><button v-for="[name, d] in days" :key="name" type="button" class="chip" :aria-pressed="modelValue === d" @click="pick(d)">{{ name }}</button></span>
    <NInput :value="text" placeholder="例如 20251224" :status="bad ? 'error' : undefined"
      :input-props="{ inputmode: 'numeric', 'aria-label': label, autocomplete: 'off', enterkeyhint: 'done' }"
      @update:value="typed" @blur="leave" @keyup.enter="leave">
      <template #suffix>
        <NPopover v-model:show="open" trigger="click" placement="bottom-end" raw :show-arrow="false">
          <template #trigger>
            <!-- mousedown.stop：不然 Naive 會先點進輸入框，手機跳出鍵盤擋住月曆 -->
            <button ref="cal" type="button" class="cal" @mousedown.stop :aria-label="`${label}：開月曆`"><Icon name="calendar" /></button>
          </template>
          <NDatePicker panel type="date" value-format="yyyy-MM-dd" :formatted-value="modelValue || null" :is-date-disabled="future" :actions="null"
            @update:formatted-value="pick" />
        </NPopover>
      </template>
    </NInput>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { NDatePicker, NInput, NPopover } from "naive-ui";
import Icon from "./Icon.vue";
import { parseDay, ymdLocal } from "../dates.js";
import { todayTaipei } from "../when.js";
import { selectOnEnter } from "../fields.js";

const props = defineProps({ modelValue: { type: String, default: null }, label: { type: String, default: "日期" },
  must: { type: String, default: "" }, // 空白時要說的話（按了「存」才給）
  days: { type: Array, default: () => [] } }); // days：[["今天", "2026-12-25"], …]
const emit = defineEmits(["update:modelValue"]);
const show = (v) => (v ? String(v).slice(0, 10).replaceAll("-", "/") : "");
const text = ref(show(props.modelValue));
const open = ref(false), cal = ref(null);
const enter = selectOnEnter(false);
const left = ref(true); // 離開欄位才說看不懂，打到一半不要跳錯誤
const bad = computed(() => left.value && props.modelValue === "");
const future = (ts) => ymdLocal(ts) > todayTaipei();
// 外面換了值（例如存好後重設）才改字；自己打字造成的不動
watch(() => props.modelValue, (v) => { if (v !== "" && v !== (parseDay(text.value, todayTaipei()) ?? null)) text.value = show(v); });

function typed(v) {
  left.value = false;
  const day = parseDay(v, todayTaipei());
  // 打滿 8 個數字就排成 2025/12/24
  text.value = day && /^\d{8}$/.test(v.trim()) ? show(day) : v;
  emit("update:modelValue", day);
}
function leave() {
  left.value = true;
  if (props.modelValue) text.value = show(props.modelValue);
}
// 月曆開著時按 Esc 只收月曆，不要連外面的面板一起關
function esc(e) { if (open.value) { e.stopPropagation(); open.value = false; } }
function pick(v) {
  if (open.value) cal.value?.focus({ preventScroll: true }); // 月曆收掉之後游標要有地方回，不然 Esc、Tab 接不下去
  open.value = false;
  left.value = true;
  text.value = show(v);
  emit("update:modelValue", v);
}
</script>

<style scoped>
.cal { display: grid; place-items: center; width: 40px; height: 40px; margin-right: -10px; padding: 0; border: 0; background: none; color: var(--accent); font-size: 18px; }
.f > .bad { color: var(--warn); white-space: nowrap; }
</style>
