<!-- 有標題的數字欄；點進去就全選，直接打新的數字，不用先刪掉舊的 -->
<template>
  <label class="f" v-bind="enter">
    <span>{{ label }}</span>
    <NInputNumber ref="el" :value="modelValue" :show-button="false" :min="min" :max="max" :precision="int ? 0 : undefined" :placeholder="placeholder"
      :input-props="{ inputmode: int ? 'numeric' : 'decimal', 'aria-label': label, enterkeyhint: 'done' }"
      @update:value="emit('update:modelValue', $event)">
      <template v-if="unit || $slots.suffix" #suffix><slot name="suffix">{{ unit }}</slot></template>
    </NInputNumber>
  </label>
</template>

<script setup>
import { ref } from "vue";
import { NInputNumber } from "naive-ui";
import { selectOnEnter } from "../fields.js";

defineProps({
  modelValue: { type: Number, default: null }, label: { type: String, required: true }, unit: { type: String, default: "" },
  placeholder: { type: String, default: "" }, int: { type: Boolean, default: false },
  min: { type: Number, default: 0 }, max: { type: Number, default: undefined },
});
const emit = defineEmits(["update:modelValue"]);
const el = ref(null);
const enter = selectOnEnter();
defineExpose({ focus: () => el.value?.focus() });
</script>
