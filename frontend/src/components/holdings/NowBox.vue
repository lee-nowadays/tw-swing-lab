<!-- 記下去會變成多少：之前 → 之後；沒變就只寫一個 -->
<template>
  <div class="now">
    <div v-for="r in rows" :key="r.name"><i>{{ r.name }}</i><span><template v-if="r.from != null"><span class="was">{{ r.from }}</span> → </template><b :class="r.cls">{{ r.to }}{{ r.tail }}</b></span></div>
    <p v-for="n in notes" :key="n.text" :class="{ warn: n.warn }">{{ n.text }}</p>
  </div>
</template>

<script setup>
defineProps({ rows: { type: Array, default: () => [] }, notes: { type: Array, default: () => [] } });
</script>
