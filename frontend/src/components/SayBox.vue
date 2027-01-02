<!-- 用講的記（使用者 12/28）：按手機鍵盤的麥克風講，或直接打字。後端用固定規則聽懂（hear.py），會改成怎樣那一份跳在最上面，按「寫進去」才寫。
     不用網頁自己收音：iOS 27 的主畫面 App 常常第二次就沒反應（WebKit bug 321436），鍵盤的麥克風是系統的，每次都能用。
     用原生的 textarea、送出時直接讀裡面的字：語音輸入放進來的字，不一定會送出每一個輸入事件。 -->
<template>
  <form class="saybox" @submit.prevent="send">
    <textarea ref="el" rows="2" maxlength="300" aria-label="語音記帳" placeholder="語音或文字輸入，例如：買進 0050 一百股，成交價八十九元" enterkeyhint="done"
      autocomplete="off" autocapitalize="off" spellcheck="false" @input="keep" @blur="keep" @keydown.enter="enter" />
    <NButton type="primary" attr-type="submit" :loading="talk.busy">下一步</NButton>
    <p v-if="talk.error" class="error" role="alert">{{ talk.error }}</p>
    <p v-if="talk.again" class="error" role="alert">{{ talk.again }}</p>
    <NButton v-if="talk.again" class="again" @click="really">不是重複，繼續新增</NButton>
    <details><summary>輸入範例</summary>
      <ul>
        <li v-for="t in LIKE" :key="t">{{ t }}</li>
      </ul>
    </details>
  </form>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { NButton } from "naive-ui";
import { really, sayIt, talk } from "../say.js";

// 例子的數字都是編的
const LIKE = ["昨天賣出 00981A 兩百股，成交價十五塊二，甲銀行入帳", "0050 現金股利三千元", "0050 券商顯示一千兩百股，均價七十五塊三", "0050 停損價設七十元",
  "甲銀行現金改成二十萬", "甲銀行轉帳五千到乙銀行", "丙銀行貸款餘額四十萬", "復原剛剛那筆"];
const el = ref(null);
const keep = () => { talk.text = el.value.value; };
onMounted(() => { el.value.value = talk.text; });
onBeforeUnmount(keep); // 講完還沒送就換頁：字留著
watch(() => talk.text, (t) => { if (el.value && el.value.value !== t) el.value.value = t; }, { flush: "sync" }); // 寫好了會清空。要馬上清：接著整頁重抓，舊的框收掉前會把裡面的字存回去

async function send() {
  if (talk.busy) return;
  if (!el.value.value.trim()) { el.value.focus(); return; }
  el.value.blur(); // 收起鍵盤，才看得到跳出來的那一份；麥克風還開著的話，最後改正的字這時才會放進來，等一下再讀
  await new Promise((r) => { setTimeout(r, 250); });
  keep();
  await sayIt(talk.text);
}
// 按 Enter 就送出；選字的 Enter 不算（Safari 選完字那一下的 isComposing 是 false，要看 229）
function enter(e) {
  if (e.shiftKey || e.isComposing || e.keyCode === 229) return;
  e.preventDefault();
  send();
}
</script>

<style scoped>
.saybox { display: grid; grid-template-columns: 1fr auto; gap: 0 8px; align-items: stretch; margin: 0 0 4px; }
.saybox textarea { font: inherit; font-size: 16px; line-height: 22px; color: var(--text); background: var(--card); border: 1px solid var(--line); border-radius: var(--r-inner);
  padding: 9px 12px; resize: none; min-width: 0; }
.saybox textarea:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
.saybox textarea::placeholder { color: var(--muted); opacity: 1; }
.saybox .n-button { height: auto; min-height: 44px; }
.saybox > :is(p, details) { grid-column: 1 / -1; margin: 8px 0 0; font-size: var(--fs-small); line-height: 20px; overflow-wrap: anywhere; }
.saybox .again { justify-self: start; margin-top: 8px; }
.saybox details { margin: 0; }
.saybox summary { color: var(--accent); min-height: 44px; display: flex; align-items: center; cursor: pointer; }
.saybox ul { list-style: none; margin: 0 0 4px; padding: 0; display: grid; gap: 6px; }
</style>
