<template>
  <div class="card muted">
    <span v-if="slow">伺服器剛睡醒，大約要等 30～60 秒…</span>
    <span v-else>載入中…</span>
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from "vue";
const slow = ref(false);
let t;
onMounted(() => { t = setTimeout(() => (slow.value = true), 4000); });
onUnmounted(() => clearTimeout(t));
</script>
