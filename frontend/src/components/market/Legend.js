import { h } from "vue";

// 圖例：[[名稱, 顏色], ...]
const Legend = (props) => h("div", { class: "legend" },
  props.items.map(([t, c]) => h("span", [h("i", { style: { background: c } }), t])));
Legend.props = ["items"];
export default Legend;
