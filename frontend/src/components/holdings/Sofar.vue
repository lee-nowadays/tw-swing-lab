<!-- 上一步，和已經選好的那件事：點了回去改；加買、賣出可以直接換 -->
<template>
  <div class="sofar">
    <button type="button" class="icon" aria-label="上一步" @click="back"><Icon name="back" /></button>
    <template v-if="trade">
      <button v-for="k in ['buy', 'sell']" :key="k" type="button" class="opt" :aria-pressed="flow.kind === k" @click="flow.kind = k">{{ ASK[k].name }}</button>
      <button type="button" class="opt" aria-label="其他交易類型" @click="what">其他</button>
    </template>
    <button v-else type="button" class="opt" :aria-label="`${ASK[flow.kind].name}，修改`" @click="what">{{ ASK[flow.kind].name }}</button>
    <NButton v-if="cancel" text class="quiet" @click="$emit('cancel')">取消</NButton>
  </div>
</template>

<script setup>
import { NButton } from "naive-ui";
import Icon from "../Icon.vue";
import { flow } from "../../flow.js";
import { ASK } from "../../record.js";

defineProps({ trade: { type: Boolean, default: false }, cancel: { type: Boolean, default: false } });
defineEmits(["cancel"]);
function back() {
  if (flow.twice) { flow.twice = null; return; }
  flow.step = flow.trail.pop() || flow.step - 1;
}
function what() { flow.trail.push(flow.step); flow.twice = null; flow.step = 1; }
</script>
