<!-- 有標題的數字欄；點進去就全選，直接打新的數字，不用先刪掉舊的。
     打的時候就更新（離開欄位才更新的話，旁邊的字這時才變、按鈕跑掉，第一下會按不到）。
     空白是 null；看不懂或超出範圍是 NaN，用的地方看到 NaN 就不要存（和 DateField 的 "" 一樣）。 -->
<template>
  <label class="f" v-bind="enter">
    <!-- 錯誤寫在標題那一行，不多一行字 -->
    <span :class="{ bad }">{{ label }}{{ bad ? `：${bad}` : "" }}</span>
    <NInput ref="el" :value="text" :placeholder="placeholder" :status="bad ? 'error' : undefined"
      :input-props="{ inputmode: int ? 'numeric' : 'decimal', 'aria-label': label, autocomplete: 'off', enterkeyhint: 'done' }"
      @update:value="typed">
      <template v-if="unit || $slots.suffix" #suffix><slot name="suffix">{{ unit }}</slot></template>
    </NInput>
  </label>
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { NInput } from "naive-ui";
import { numberProblem, selectOnEnter } from "../fields.js";

const props = defineProps({
  modelValue: { type: Number, default: null }, label: { type: String, required: true }, unit: { type: String, default: "" },
  placeholder: { type: String, default: "" }, int: { type: Boolean, default: false },
  min: { type: Number, default: 0 }, max: { type: Number, default: undefined },
  must: { type: String, default: "" }, // 空白時要說的話（按了「存」才給，例如「要填」）
});
const emit = defineEmits(["update:modelValue"]);
const el = ref(null);
const enter = selectOnEnter();
const show = (v) => (v == null || Number.isNaN(v) ? "" : String(v));
const text = ref(show(props.modelValue));
const wrong = computed(() => numberProblem(text.value, props));
const bad = computed(() => wrong.value || (text.value ? "" : props.must));
const value = () => (!text.value ? null : wrong.value ? NaN : Number(text.value));
// 外面換了值（全部、收盤價、存好後清空）才改字；自己打字造成的不動
watch(() => props.modelValue, (v) => { if (!Object.is(v ?? null, value())) text.value = show(v); });
function typed(v) { text.value = v; emit("update:modelValue", value()); }
// 上次離開時是看不懂的字：字已經不在了，當成空白
onMounted(() => { if (Number.isNaN(props.modelValue)) emit("update:modelValue", null); });
defineExpose({ focus: () => el.value?.focus() });
</script>

<style scoped>
.f > .bad { color: var(--warn); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
