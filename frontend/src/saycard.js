// 「要寫進去嗎？」那張卡的動作（畫面在 components/VoiceWaiting.vue）。寫在這裡，測試才能真的一步一步走過（tests/saycard.test.js）。
// 三件不能說錯的事：寫了說寫了、沒寫說沒寫、不知道就去問清楚。同一份送幾次「寫進去」後端都只寫一次。
import { computed, ref } from "vue";
import { dropIt, getWaiting, pickBank, said, sayIt, talk, writeIt } from "./say.js";

const AGAIN = 1500; // 沒拿到新的那一份，隔多久再看一次
const refused = (e) => e.status >= 400 && e.status < 500; // 後端說了不行；其他的（斷線、500）不知道做了沒

// opts：onNew＝換成新的一張、onWrote＝寫好了（畫面重抓）
export function sayCard({ onNew = () => {}, onWrote = () => {}, armMs = 1000 } = {}) {
  const job = ref(null), minutes = ref(0), ready = ref(false), busy = ref(false), error = ref(""), done = ref(""), note = ref(""), undoId = ref(null);
  const twice = ref(null); // 選了銀行，那家剛剛已經有一筆一樣的：{ text, bank, ok, n }
  const fromText = computed(() => (job.value?.way === "in" ? "選擇入帳銀行" : "選擇扣款銀行"));
  let until = 0, asked = 0, arm = 0, unsure = 0, missed = false, carry = ""; // carry：寫的時候又講了一句，前一份的結果跟著新的一張說

  const wrote = (id, undo) => {
    undoId.value = undo ? null : id;
    done.value = undo ? "已復原。" : `已儲存（第 ${id} 筆）。`;
    said(id);
    onWrote();
  };
  const close = (text) => { job.value = null; undoId.value = null; twice.value = null; done.value = text; };

  async function look() {
    if (busy.value) { missed = true; return; }
    const mine = ++asked;
    let w;
    try { w = await getWaiting(); } catch { return; } // 讀不到就維持原樣，下次再看
    if (busy.value || mine !== asked) return; // 後來又問過、又按過：這份回答是舊的
    const was = job.value;
    if (was && unsure === was.id && w?.id !== was.id) { // 剛才按了「寫進去」、回應斷在半路：先問清楚再換下一張，不會寫兩次
      if (!w) { await press(true); return; }
      unsure = 0;
      carry = await settle(was);
      if (mine !== asked) return;
    }
    if (!w) {
      carry = "";
      if (was) await gone(was, mine);
      return;
    }
    until = Date.now() + w.seconds * 1000;
    minutes.value = Math.max(1, Math.floor(w.seconds / 60));
    if (was?.id === w.id) return;
    // 突然跳出來會把下面的東西往下推，正要按別的可能會按到：先等一秒才能按
    ready.value = false; error.value = ""; done.value = ""; twice.value = null; job.value = w; note.value = carry && `前一筆：${carry}`; carry = ""; unsure = 0;
    if (talk.lost) Object.assign(talk, { lost: false, id: w.id, error: "" }); // 講的時候回應斷了、其實準備好了
    clearTimeout(arm);
    arm = setTimeout(() => { ready.value = true; }, armMs);
    onNew();
  }
  // 那一份不在等了：可能過期，也可能在別台按了。問過才說（按「不要」對寫好的沒有影響）
  async function gone({ id, undo: back }, mine) {
    let r = null;
    try { r = await dropIt(id); } catch { /* 下面說不確定 */ }
    if (mine !== asked || job.value?.id !== id) return;
    close(!r ? "這筆已逾時或已處理，請到持股頁、資產頁確認有沒有儲存。" : Date.now() > until ? "已逾時，沒有儲存。請再說一次。" : "");
    if (r?.saved) wrote(id, back);
  }
  // 下一份已經來了，上一份到底寫了沒
  async function settle({ id, undo: back }) {
    try { await writeIt(id); } catch (e) { return refused(e) ? "" : `無法確認第 ${id} 筆有沒有儲存，請到持股頁、資產頁確認。`; } // 沒寫的，新的那一份自己會說「前一份還沒按，不會寫」
    said(id);
    onWrote();
    return back ? "已復原。" : `已儲存（第 ${id} 筆）。`;
  }

  // 在輸入框講好了、換了銀行：馬上拿那一份，拿不到再試兩次（之後還有每 20 秒那一輪）。回傳有沒有拿到新的
  async function fetchNew() {
    const was = job.value?.id;
    for (let n = 0; n < 3 && (!job.value || job.value.id === was); n += 1) {
      if (n) await new Promise((r) => { setTimeout(r, AGAIN); });
      await look();
    }
    if (!job.value || job.value.id === was) return false;
    return true;
  }

  // 選了錢從哪一家扣：同一份重新試算，換成新的一張。失敗的話原來那張和按鈕都還在
  async function pick(bank, again = []) {
    const { id } = job.value;
    asked += 1;
    busy.value = true; error.value = ""; twice.value = null;
    let r = null, stale = false;
    try { r = await pickBank(id, bank, again); } catch (e) {
      if (e.status === 409) { stale = true; close(e.message); carry = e.message; onWrote(); } // 那一份已經寫了、復原了或作廢了：後端說清楚了
      else error.value = `${e.message}。沒有選到${bank}`;
      if (refused(e)) r = {};
    } finally { busy.value = false; }
    if (r?.again) { twice.value = { text: r.again, bank, ok: again, n: r.n }; return; }
    const same = talk.id === id; // 框裡那一句現在是新的這一份
    if (r?.id && same) talk.id = r.id;
    if (stale) await look();
    else if ((!r || r.id) && await fetchNew() && !r && same) talk.id = job.value.id; // 回應斷在半路：可能已經換好了
  }
  const pickAgain = () => pick(twice.value.bank, [...twice.value.ok, twice.value.n]);

  // 剛寫好就發現記錯：準備一份復原，一樣要再按一次才算
  async function undo() {
    await sayIt(`復原第 ${undoId.value} 筆`);
    if (talk.error) { done.value = talk.error; talk.error = ""; }
  }

  async function press(yes) {
    const { id, undo: back } = job.value;
    asked += 1; // 之前問的「現在等哪一份」都算舊的
    busy.value = true; error.value = ""; missed = false;
    try {
      const r = yes ? await writeIt(id) : await dropIt(id);
      close("已取消，資料未修改。");
      note.value = "";
      if (yes) wrote(id, back);
      else if (r.saved) { wrote(id, back); done.value = back ? "先前已復原。" : `先前已儲存（第 ${id} 筆）。`; }
    } catch (e) {
      if (refused(e)) close(e.message); // 作廢、過期、數字又變了：後端說了沒寫
      else {
        if (yes) unsure = id;
        const what = e.message.replace(/，請稍後再試$/, ""); // 這裡要他再按一次，不能又叫他稍後
        error.value = yes ? `${what}，無法確認有沒有儲存。請再按一次，不會重複儲存。` : `${what}，請再按一次。`;
      }
    } finally { busy.value = false; }
    if (missed) { // 寫的時候又講了一句
      missed = false;
      carry = done.value;
      await look();
    }
  }
  return { job, minutes, ready, busy, error, done, note, undoId, twice, fromText, look, fetchNew, pick, pickAgain, undo, press };
}
