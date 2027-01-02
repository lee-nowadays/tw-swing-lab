import { h } from "vue";

// 圖例：[[名稱, 顏色, 虛線], ...]。虛線給和圖上一樣的「畫幾格 空幾格」，兩條都是虛線時才分得出來；true＝4 3
const swatch = (c, dash) => {
  if (!dash) return { background: c };
  const [on, off] = String(dash === true ? "4 3" : dash).split(" ").map(Number);
  return { background: `repeating-linear-gradient(90deg, ${c} 0 ${on}px, transparent ${on}px ${on + off}px)` };
};
const Legend = (props) => h("div", { class: "legend" },
  props.items.map(([t, c, dash]) => h("span", [h("i", { style: swatch(c, dash) }), t])));
Legend.props = ["items"];
export default Legend;
