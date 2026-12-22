// 確認視窗：用 Naive UI 的對話框取代瀏覽器的 confirm()（手機上比較好看、字不會被截掉）
// 用法：const dialog = useDialog(); if (!(await ask(dialog, "確定嗎？"))) return;
export function ask(dialog, content, { title = "確認一下", yes = "確定", no = "取消", danger = false } = {}) {
  return new Promise((resolve) => {
    let done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    dialog[danger ? "error" : "warning"]({
      title, content, positiveText: yes, negativeText: no, maskClosable: true,
      style: "max-width: 92vw; white-space: pre-line;",
      onPositiveClick: () => finish(true), onNegativeClick: () => finish(false),
      onClose: () => finish(false), onMaskClick: () => finish(false), onAfterLeave: () => finish(false),
    });
  });
}
