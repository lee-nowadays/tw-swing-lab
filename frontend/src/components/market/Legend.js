import { h } from "vue";

// 圖例：[[名稱, 顏色, 虛線], ...]
const swatch = (c, dash) => ({ background: dash ? `repeating-linear-gradient(90deg, ${c} 0 4px, transparent 4px 7px)` : c });
const Legend = (props) => h("div", { class: "legend" },
  props.items.map(([t, c, dash]) => h("span", [h("i", { style: swatch(c, dash) }), t])));
Legend.props = ["items"];
export default Legend;
