<!-- 一筆紀錄：明細或賣出 -->
<template>
  <button type="button" class="log">
    <span><span class="t"><b>{{ x.name }}</b><template v-if="!inStock">{{ x.h.stock_id }} <i>{{ x.h.name }}</i></template></span>
      <span class="r num"><i v-if="line.lab" class="lab">{{ line.lab }}</i><b :class="line.cls">{{ line.right }}</b></span></span>
    <span class="subs num"><span>{{ line.sub }}</span><span class="r">{{ line.after }}</span></span>
  </button>
</template>

<script setup>
import { computed } from "vue";
import { logLine } from "../../record.js";
const props = defineProps({ x: { type: Object, required: true }, inStock: { type: Boolean, default: false } });
const line = computed(() => logLine(props.x, props.inStock));
</script>
