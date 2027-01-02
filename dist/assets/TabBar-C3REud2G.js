import{a1 as It,a2 as ve,a3 as Ot,A as Ge,z as jt,p as T,n as y,J as Ht,C as Ft,X as Dt,V as Ke,h as r,m as w,i as l,j as _,k as Vt,B as Mt,u as Je,a4 as Se,q as Nt,t as Ut,v as qt,r as Ie,$ as Oe,a5 as Xt,y as X,x as ue,_ as Gt}from"./index-DZDOwkt2.js";import{A as Kt}from"./Add-cbVWqoUe.js";import{G as se,e as K,b as s,c as p,S as he,F,m as A,i as Jt,h as oe,P as ie,V as Re,g as W,ap as Zt,w as Y,N as Ze,ax as Qt,D as Yt,at as je,ay as ea,a2 as ee,M as pe,a6 as ta,a7 as aa,$ as ra,q as na,a0 as oa,H as G,a5 as ia,v as sa,x as He,f as la,d as Fe,n as da,I as ca,t as De,ag as ba}from"./vue-7V5oMvr3.js";var fa=/\s/;function ua(e){for(var o=e.length;o--&&fa.test(e.charAt(o)););return o}var pa=/^\s+/;function va(e){return e&&e.slice(0,ua(e)+1).replace(pa,"")}var Ve=NaN,ha=/^[-+]0x[0-9a-f]+$/i,ga=/^0b[01]+$/i,ma=/^0o[0-7]+$/i,xa=parseInt;function Me(e){if(typeof e=="number")return e;if(It(e))return Ve;if(ve(e)){var o=typeof e.valueOf=="function"?e.valueOf():e;e=ve(o)?o+"":o}if(typeof e!="string")return e===0?e:+e;e=va(e);var i=ga.test(e);return i||ma.test(e)?xa(e.slice(2),i?2:8):ha.test(e)?Ve:+e}var Te=function(){return Ot.Date.now()},ya="Expected a function",Ca=Math.max,wa=Math.min;function Sa(e,o,i){var f,g,m,c,b,v,u=0,z=!1,x=!1,P=!0;if(typeof e!="function")throw new TypeError(ya);o=Me(o)||0,ve(i)&&(z=!!i.leading,x="maxWait"in i,m=x?Ca(Me(i.maxWait)||0,o):m,P="trailing"in i?!!i.trailing:P);function B(h){var L=f,N=g;return f=g=void 0,u=h,c=e.apply(N,L),c}function E(h){return u=h,b=setTimeout(I,o),z?B(h):c}function k(h){var L=h-v,N=h-u,H=o-L;return x?wa(H,m-N):H}function V(h){var L=h-v,N=h-u;return v===void 0||L>=o||L<0||x&&N>=m}function I(){var h=Te();if(V(h))return J(h);b=setTimeout(I,k(h))}function J(h){return b=void 0,P&&f?B(h):(f=g=void 0,c)}function Q(){b!==void 0&&clearTimeout(b),u=0,f=v=g=b=void 0}function q(){return b===void 0?c:J(Te())}function M(){var h=Te(),L=V(h);if(f=arguments,g=this,v=h,L){if(b===void 0)return E(v);if(x)return clearTimeout(b),b=setTimeout(I,o),B(v)}return b===void 0&&(b=setTimeout(I,o)),c}return M.cancel=Q,M.flush=q,M}var Ra="Expected a function";function Ta(e,o,i){var f=!0,g=!0;if(typeof e!="function")throw new TypeError(Ra);return ve(i)&&(f="leading"in i?!!i.leading:f,g="trailing"in i?!!i.trailing:g),Sa(e,o,{leading:f,maxWait:o,trailing:g})}var za=se({name:"ChevronLeft",render(){return(()=>{const e=Ge("dfe229c2639b2082");return e[0]||(e[0]=K("svg",{viewBox:"0 0 16 16",fill:"none",xmlns:"http://www.w3.org/2000/svg"},[K("path",{d:"M10.3536 3.14645C10.5488 3.34171 10.5488 3.65829 10.3536 3.85355L6.20711 8L10.3536 12.1464C10.5488 12.3417 10.5488 12.6583 10.3536 12.8536C10.1583 13.0488 9.84171 13.0488 9.64645 12.8536L5.14645 8.35355C4.95118 8.15829 4.95118 7.84171 5.14645 7.64645L9.64645 3.14645C9.84171 2.95118 10.1583 2.95118 10.3536 3.14645Z",fill:"currentColor"})],-1))})()}}),$a=se({name:"ChevronRight",render(){return(()=>{const e=Ge("6ab04425f4fcb756");return e[0]||(e[0]=K("svg",{viewBox:"0 0 16 16",fill:"none",xmlns:"http://www.w3.org/2000/svg"},[K("path",{d:"M5.64645 3.14645C5.45118 3.34171 5.45118 3.65829 5.64645 3.85355L9.79289 8L5.64645 12.1464C5.45118 12.3417 5.45118 12.6583 5.64645 12.8536C5.84171 13.0488 6.15829 13.0488 6.35355 12.8536L10.8536 8.35355C11.0488 8.15829 11.0488 7.84171 10.8536 7.64645L6.35355 3.14645C6.15829 2.95118 5.84171 2.95118 5.64645 3.14645Z",fill:"currentColor"})],-1))})()}});const Qe=jt("n-tabs"),ka={tab:[String,Number,Object,Function],name:{type:[String,Number],required:!0},disabled:Boolean,displayDirective:{type:String,default:"if"},closable:{type:Boolean,default:void 0},tabProps:Object,label:[String,Number,Object,Function]},Pa=["data-name","data-disabled"],Ba={internalLeftPadded:Boolean,internalAddable:Boolean,internalCreatedByPane:Boolean,...Dt(ka,["displayDirective"])};var ge=se({__TAB__:!0,inheritAttrs:!1,name:"Tab",props:Ba,setup(e){const{mergedClsPrefixRef:o,valueRef:i,typeRef:f,closableRef:g,tabStyleRef:m,addTabStyleRef:c,tabClassRef:b,addTabClassRef:v,tabChangeIdRef:u,onBeforeLeaveRef:z,triggerRef:x,handleAdd:P,activateTab:B,handleClose:E}=Jt(Qe);return{trigger:x,mergedClosable:oe(()=>{if(e.internalAddable)return!1;const{closable:k}=e;return k===void 0?g.value:k}),style:m,addStyle:c,tabClass:b,addTabClass:v,clsPrefix:o,value:i,type:f,handleClose(k){k.stopPropagation(),!e.disabled&&E(e.name)},activateTab(){if(e.disabled)return;if(e.internalAddable){P();return}const{name:k}=e,V=++u.id;if(k!==i.value){const{value:I}=z;I?Promise.resolve(I(e.name,i.value)).then(J=>{J&&u.id===V&&B(k)}):B(k)}}}},render(){const{internalAddable:e,clsPrefix:o,name:i,disabled:f,label:g,tab:m,value:c,mergedClosable:b,trigger:v,$slots:{default:u}}=this,z=g??m;return s(),p("div",{class:T(`${o}-tabs-tab-wrapper`)},[this.internalLeftPadded?(s(),p("div",{key:0,class:T(`${o}-tabs-tab-pad`)},null,2)):y(()=>null),(s(),p("div",he({key:i,"data-name":i,"data-disabled":f?!0:void 0},he({class:[`${o}-tabs-tab`,c===i&&`${o}-tabs-tab--active`,f&&`${o}-tabs-tab--disabled`,b&&`${o}-tabs-tab--closable`,e&&`${o}-tabs-tab--addable`,e?this.addTabClass:this.tabClass],onClick:v==="click"?this.activateTab:void 0,onMouseenter:v==="hover"?this.activateTab:void 0,style:e?this.addStyle:this.style},this.internalCreatedByPane?this.tabProps||{}:this.$attrs)),[K("span",{class:T(`${o}-tabs-tab__label`)},[e?(s(),p(F,{key:0},[K("div",{class:T(`${o}-tabs-tab__height-placeholder`)}," ",2),(s(),A(Ke,{clsPrefix:o},{default:()=>(s(),A(Kt))},1032,["clsPrefix"]))],64)):(s(),p(F,{key:1},[u?(s(),p(F,{key:0},[y(()=>u())],64)):(s(),p(F,{key:1},[typeof z=="object"?(s(),p(F,{key:0},[y(()=>z)],64)):(s(),p(F,{key:1},[y(()=>Ht(z??i))],64))],64))],64))],2),b&&this.type==="card"?(s(),A(Ft,{key:0,clsPrefix:o,class:T(`${o}-tabs-tab__close`),onClick:this.handleClose,disabled:f},null,8,["clsPrefix","class","onClick","disabled"])):y(()=>null)],16,Pa))],2)}}),La=r("tabs",`
 box-sizing: border-box;
 width: 100%;
 display: flex;
 flex-direction: column;
 transition:
 background-color .3s var(--n-bezier),
 border-color .3s var(--n-bezier);
`,[w("&.transition-disabled",[r("tabs-tab",`
 transition: none !important;
 `),r("tabs-nav-scroll-content",`
 transition: none !important;
 `),r("tabs-tab-pad",`
 transition: none !important;
 `)]),l("segment-type",[r("tabs-rail",[w("&.transition-disabled",[r("tabs-capsule",`
 transition: none;
 `)])])]),l("top",[r("tab-pane",`
 padding: var(--n-pane-padding-top) var(--n-pane-padding-right) var(--n-pane-padding-bottom) var(--n-pane-padding-left);
 `)]),l("left",[r("tab-pane",`
 padding: var(--n-pane-padding-right) var(--n-pane-padding-bottom) var(--n-pane-padding-left) var(--n-pane-padding-top);
 `)]),l("left, right",`
 flex-direction: row;
 `,[r("tabs-bar",`
 width: 2px;
 right: 0;
 transition:
 top .2s var(--n-bezier),
 max-height .2s var(--n-bezier),
 background-color .3s var(--n-bezier);
 `),r("tabs-tab",`
 padding: var(--n-tab-padding-vertical); 
 `)]),l("right",`
 flex-direction: row-reverse;
 `,[r("tab-pane",`
 padding: var(--n-pane-padding-left) var(--n-pane-padding-top) var(--n-pane-padding-right) var(--n-pane-padding-bottom);
 `),r("tabs-bar",`
 left: 0;
 `)]),l("bottom",`
 flex-direction: column-reverse;
 justify-content: flex-end;
 `,[r("tab-pane",`
 padding: var(--n-pane-padding-bottom) var(--n-pane-padding-right) var(--n-pane-padding-top) var(--n-pane-padding-left);
 `),r("tabs-bar",`
 top: 0;
 `)]),r("tabs-rail",`
 position: relative;
 padding: 3px;
 border-radius: var(--n-tab-border-radius);
 width: 100%;
 background-color: var(--n-color-segment);
 transition: background-color .3s var(--n-bezier);
 display: flex;
 align-items: center;
 `,[r("tabs-capsule",`
 border-radius: var(--n-tab-border-radius);
 position: absolute;
 left: 0;
 top: 0;
 pointer-events: none;
 background-color: var(--n-tab-color-segment);
 box-shadow: 0 1px 3px 0 rgba(0, 0, 0, .08);
 transition: transform 0.3s var(--n-bezier);
 `),r("tabs-tab-wrapper",`
 flex-basis: 0;
 flex-grow: 1;
 display: flex;
 align-items: center;
 justify-content: center;
 `,[r("tabs-tab",`
 overflow: hidden;
 border-radius: var(--n-tab-border-radius);
 width: 100%;
 display: flex;
 align-items: center;
 justify-content: center;
 `,[l("active",`
 font-weight: var(--n-font-weight-strong);
 color: var(--n-tab-text-color-active);
 `),w("&:hover",`
 color: var(--n-tab-text-color-hover);
 `)])])]),l("flex",[r("tabs-nav",`
 width: 100%;
 position: relative;
 `,[r("tabs-wrapper",`
 width: 100%;
 `,[r("tabs-tab",`
 margin-right: 0;
 `)])])]),r("tabs-nav",`
 box-sizing: border-box;
 line-height: 1.5;
 display: flex;
 transition: border-color .3s var(--n-bezier);
 `,[_("prefix, suffix",`
 display: flex;
 align-items: center;
 `),_("prefix","padding-right: 16px;"),_("suffix","padding-left: 16px;")]),l("top, bottom",[w(">",[r("tabs-nav",[r("tabs-nav-scroll-wrapper",[w("&::before",`
 top: 0;
 bottom: 0;
 left: 0;
 width: 20px;
 `),w("&::after",`
 top: 0;
 bottom: 0;
 right: 0;
 width: 20px;
 `),l("shadow-start",[w("&::before",`
 box-shadow: inset 10px 0 8px -8px rgba(0, 0, 0, .12);
 `)]),l("shadow-end",[w("&::after",`
 box-shadow: inset -10px 0 8px -8px rgba(0, 0, 0, .12);
 `)])])])])]),l("left, right",[r("tabs-nav-scroll-content",`
 flex-direction: column;
 `),w(">",[r("tabs-nav",[r("tabs-nav-scroll-wrapper",[w("&::before",`
 top: 0;
 left: 0;
 right: 0;
 height: 20px;
 `),w("&::after",`
 bottom: 0;
 left: 0;
 right: 0;
 height: 20px;
 `),l("shadow-start",[w("&::before",`
 box-shadow: inset 0 10px 8px -8px rgba(0, 0, 0, .12);
 `)]),l("shadow-end",[w("&::after",`
 box-shadow: inset 0 -10px 8px -8px rgba(0, 0, 0, .12);
 `)])])])])]),r("tabs-nav-scroll-wrapper",`
 flex: 1;
 position: relative;
 overflow: hidden;
 `,[r("tabs-nav-y-scroll",`
 height: 100%;
 width: 100%;
 overflow-y: auto; 
 scrollbar-width: none;
 `,[w("&::-webkit-scrollbar, &::-webkit-scrollbar-track-piece, &::-webkit-scrollbar-thumb",`
 width: 0;
 height: 0;
 display: none;
 `)]),w("&::before, &::after",`
 transition: box-shadow .3s var(--n-bezier);
 pointer-events: none;
 content: "";
 position: absolute;
 z-index: 1;
 `),w("&.transition-disabled",[w("&::before, &::after",`
 transition: none;
 `)])]),r("tabs-nav-scroll-content",`
 display: flex;
 position: relative;
 min-width: 100%;
 min-height: 100%;
 width: fit-content;
 box-sizing: border-box;
 `),r("tabs-wrapper",`
 display: inline-flex;
 flex-wrap: nowrap;
 position: relative;
 `),r("tabs-tab-wrapper",`
 display: flex;
 flex-wrap: nowrap;
 flex-shrink: 0;
 flex-grow: 0;
 `),r("tabs-tab",`
 cursor: pointer;
 white-space: nowrap;
 flex-wrap: nowrap;
 display: inline-flex;
 align-items: center;
 color: var(--n-tab-text-color);
 font-size: var(--n-tab-font-size);
 background-clip: padding-box;
 padding: var(--n-tab-padding);
 transition:
 box-shadow .3s var(--n-bezier),
 color .3s var(--n-bezier),
 background-color .3s var(--n-bezier),
 border-color .3s var(--n-bezier);
 `,[l("disabled",{cursor:"not-allowed"}),_("close",`
 margin-inline-start: 6px;
 transition:
 background-color .3s var(--n-bezier),
 color .3s var(--n-bezier);
 `),_("label",`
 display: flex;
 align-items: center;
 z-index: 1;
 `)]),r("tabs-bar",`
 position: absolute;
 bottom: 0;
 height: 2px;
 border-radius: 1px;
 background-color: var(--n-bar-color);
 transition:
 left .2s var(--n-bezier),
 max-width .2s var(--n-bezier),
 opacity .3s var(--n-bezier),
 background-color .3s var(--n-bezier);
 `,[w("&.transition-disabled",`
 transition: none;
 `),l("disabled",`
 background-color: var(--n-tab-text-color-disabled)
 `)]),r("tabs-pane-wrapper",`
 position: relative;
 overflow: hidden;
 transition: max-height .2s var(--n-bezier);
 `),r("tab-pane",`
 color: var(--n-pane-text-color);
 width: 100%;
 transition:
 color .3s var(--n-bezier),
 background-color .3s var(--n-bezier),
 opacity .2s var(--n-bezier);
 left: 0;
 right: 0;
 top: 0;
 `,[w("&.next-transition-leave-active, &.prev-transition-leave-active, &.next-transition-enter-active, &.prev-transition-enter-active",`
 transition:
 color .3s var(--n-bezier),
 background-color .3s var(--n-bezier),
 transform .2s var(--n-bezier),
 opacity .2s var(--n-bezier);
 `),w("&.next-transition-leave-active, &.prev-transition-leave-active",`
 position: absolute;
 `),w("&.next-transition-enter-from, &.prev-transition-leave-to",`
 transform: translateX(32px);
 opacity: 0;
 `),w("&.next-transition-leave-to, &.prev-transition-enter-from",`
 transform: translateX(-32px);
 opacity: 0;
 `),w("&.next-transition-leave-from, &.next-transition-enter-to, &.prev-transition-leave-from, &.prev-transition-enter-to",`
 transform: translateX(0);
 opacity: 1;
 `)]),r("tabs-tab-pad",`
 box-sizing: border-box;
 width: var(--n-tab-gap);
 flex-grow: 0;
 flex-shrink: 0;
 `),l("line-type, bar-type",[r("tabs-tab",`
 font-weight: var(--n-tab-font-weight);
 box-sizing: border-box;
 vertical-align: bottom;
 `,[w("&:hover",{color:"var(--n-tab-text-color-hover)"}),l("active",`
 color: var(--n-tab-text-color-active);
 font-weight: var(--n-tab-font-weight-active);
 `),l("disabled",{color:"var(--n-tab-text-color-disabled)"})])]),r("tabs-nav",[_("prefix, suffix",`
 border-color: var(--n-tab-border-color);
 `),r("tabs-nav-scroll-content",`
 border-color: var(--n-tab-border-color);
 `),l("line-type",[l("top",[_("prefix, suffix",`
 border-bottom: 1px solid var(--n-tab-border-color);
 `),r("tabs-nav-scroll-content",`
 border-bottom: 1px solid var(--n-tab-border-color);
 `),r("tabs-bar",`
 bottom: -1px;
 `)]),l("left",[_("prefix, suffix",`
 border-right: 1px solid var(--n-tab-border-color);
 `),r("tabs-nav-scroll-content",`
 border-right: 1px solid var(--n-tab-border-color);
 `),r("tabs-bar",`
 right: -1px;
 `)]),l("right",[_("prefix, suffix",`
 border-left: 1px solid var(--n-tab-border-color);
 `),r("tabs-nav-scroll-content",`
 border-left: 1px solid var(--n-tab-border-color);
 `),r("tabs-bar",`
 left: -1px;
 `)]),l("bottom",[_("prefix, suffix",`
 border-top: 1px solid var(--n-tab-border-color);
 `),r("tabs-nav-scroll-content",`
 border-top: 1px solid var(--n-tab-border-color);
 `),r("tabs-bar",`
 top: -1px;
 `)]),_("prefix, suffix",`
 transition: border-color .3s var(--n-bezier);
 `),r("tabs-nav-scroll-content",`
 transition: border-color .3s var(--n-bezier);
 `),r("tabs-bar",`
 border-radius: 0;
 `)]),l("card-type",[_("prefix, suffix",`
 transition: border-color .3s var(--n-bezier);
 `),r("tabs-pad",`
 flex-grow: 1;
 transition: border-color .3s var(--n-bezier);
 `),r("tabs-tab-pad",`
 transition: border-color .3s var(--n-bezier);
 `),r("tabs-tab",`
 font-weight: var(--n-tab-font-weight);
 border: 1px solid var(--n-tab-border-color);
 background-color: var(--n-tab-color);
 box-sizing: border-box;
 position: relative;
 vertical-align: bottom;
 display: flex;
 justify-content: space-between;
 font-size: var(--n-tab-font-size);
 color: var(--n-tab-text-color);
 `,[l("addable",`
 padding-left: 8px;
 padding-right: 8px;
 font-size: 16px;
 justify-content: center;
 `,[_("height-placeholder",`
 width: 0;
 font-size: var(--n-tab-font-size);
 `),Vt("disabled",[w("&:hover",`
 color: var(--n-tab-text-color-hover);
 `)])]),l("closable","padding-inline-end: 8px;"),l("active",`
 background-color: #0000;
 font-weight: var(--n-tab-font-weight-active);
 color: var(--n-tab-text-color-active);
 `),l("disabled","color: var(--n-tab-text-color-disabled);")])]),l("left, right",`
 flex-direction: column; 
 `,[_("prefix, suffix",`
 padding: var(--n-tab-padding-vertical);
 `),r("tabs-wrapper",`
 flex-direction: column;
 `),r("tabs-tab-wrapper",`
 flex-direction: column;
 `,[r("tabs-tab-pad",`
 height: var(--n-tab-gap-vertical);
 width: 100%;
 `)])]),l("top",[l("card-type",[r("tabs-scroll-padding","border-bottom: 1px solid var(--n-tab-border-color);"),_("prefix, suffix",`
 border-bottom: 1px solid var(--n-tab-border-color);
 `),r("tabs-tab",`
 border-top-left-radius: var(--n-tab-border-radius);
 border-top-right-radius: var(--n-tab-border-radius);
 `,[l("active",`
 border-bottom: 1px solid #0000;
 `)]),r("tabs-tab-pad",`
 border-bottom: 1px solid var(--n-tab-border-color);
 `),r("tabs-pad",`
 border-bottom: 1px solid var(--n-tab-border-color);
 `)])]),l("left",[l("card-type",[r("tabs-scroll-padding","border-right: 1px solid var(--n-tab-border-color);"),_("prefix, suffix",`
 border-right: 1px solid var(--n-tab-border-color);
 `),r("tabs-tab",`
 border-top-left-radius: var(--n-tab-border-radius);
 border-bottom-left-radius: var(--n-tab-border-radius);
 `,[l("active",`
 border-right: 1px solid #0000;
 `)]),r("tabs-tab-pad",`
 border-right: 1px solid var(--n-tab-border-color);
 `),r("tabs-pad",`
 border-right: 1px solid var(--n-tab-border-color);
 `)])]),l("right",[l("card-type",[r("tabs-scroll-padding","border-left: 1px solid var(--n-tab-border-color);"),_("prefix, suffix",`
 border-left: 1px solid var(--n-tab-border-color);
 `),r("tabs-tab",`
 border-top-right-radius: var(--n-tab-border-radius);
 border-bottom-right-radius: var(--n-tab-border-radius);
 `,[l("active",`
 border-left: 1px solid #0000;
 `)]),r("tabs-tab-pad",`
 border-left: 1px solid var(--n-tab-border-color);
 `),r("tabs-pad",`
 border-left: 1px solid var(--n-tab-border-color);
 `)])]),l("bottom",[l("card-type",[r("tabs-scroll-padding","border-top: 1px solid var(--n-tab-border-color);"),_("prefix, suffix",`
 border-top: 1px solid var(--n-tab-border-color);
 `),r("tabs-tab",`
 border-bottom-left-radius: var(--n-tab-border-radius);
 border-bottom-right-radius: var(--n-tab-border-radius);
 `,[l("active",`
 border-top: 1px solid #0000;
 `)]),r("tabs-tab-pad",`
 border-top: 1px solid var(--n-tab-border-color);
 `),r("tabs-pad",`
 border-top: 1px solid var(--n-tab-border-color);
 `)])])]),r("tabs-scroll-button",[l("start",`
 padding-left: 10px;
 padding-right: 6px;
 `),l("end",`
 padding-right: 10px;
 padding-left: 6px;
 `),l("up",`
 padding-bottom: 10px;
 `),l("down",`
 padding-top: 10px;
 `)])]),Ne=se({name:"TabsButton",props:{type:{type:String,default:"next"},mergedClsPrefix:{type:String,required:!0},vertical:Boolean,disabled:Boolean,rtl:Boolean,theme:Object,themeOverrides:Object,onClick:Function},setup(e){return{handleClick:()=>{var i;e.disabled||(i=e.onClick)==null||i.call(e,e.type)}}},render(){const{mergedClsPrefix:e,disabled:o,type:i,vertical:f,rtl:g,theme:m,themeOverrides:c,handleClick:b}=this,v=i==="next",u=f?v:g?!v:v;return s(),A(Mt,{text:!0,disabled:o,size:"small",theme:m,themeOverrides:c,onClick:b,class:T([`${e}-tabs-scroll-button`,!f&&i==="prev"&&`${e}-tabs-scroll-button--start`,!f&&i==="next"&&`${e}-tabs-scroll-button--end`,f&&i==="prev"&&`${e}-tabs-scroll-button--up`,f&&i==="next"&&`${e}-tabs-scroll-button--down`])},{icon:()=>(s(),A(Ke,{clsPrefix:e,style:ie(f?{transform:"rotate(90deg)"}:void 0)},{default:()=>u?(s(),A($a,{key:1})):(s(),A(za,{key:2}))},1032,["clsPrefix","style"]))},1032,["disabled","theme","themeOverrides","onClick","class"])}});const ze=Ta,_a={...Je.props,value:[String,Number],defaultValue:[String,Number],trigger:{type:String,default:"click"},type:{type:String,default:"bar"},closable:Boolean,justifyContent:String,size:String,placement:{type:String,default:"top"},tabStyle:[String,Object],tabClass:String,addTabStyle:[String,Object],addTabClass:String,barWidth:Number,paneClass:String,paneStyle:[String,Object],paneWrapperClass:String,paneWrapperStyle:[String,Object],addable:[Boolean,Object],tabsPadding:{type:Number,default:0},animated:Boolean,onBeforeLeave:Function,onAdd:Function,"onUpdate:value":[Function,Array],onUpdateValue:[Function,Array],onClose:[Function,Array],labelSize:String,activeName:[String,Number],onActiveNameChange:[Function,Array],showScrollButton:Boolean,centerActiveTab:Boolean};var Wa=se({name:"Tabs",props:_a,slots:Object,setup(e,{slots:o}){var Ae,Ee;const{mergedClsPrefixRef:i,inlineThemeDisabled:f,mergedComponentPropsRef:g,mergedRtlRef:m}=Nt(e),c=Ut("Tabs",m,i),b=oe(()=>{const{placement:t}=e;return t==="start"?c!=null&&c.value?"right":"left":t==="end"?c!=null&&c.value?"left":"right":t}),v=Je("Tabs","-tabs",La,Xt,e,i),u=W(null),z=W(null),x=W(null),P=W(null),B=W(null),E=W(null),k=W(null),V=W(!0),I=W(!0),J=je(e,["labelSize","size"]),Q=oe(()=>{var a,n;if(J.value)return J.value;const t=(n=(a=g==null?void 0:g.value)==null?void 0:a.Tabs)==null?void 0:n.size;return t||"medium"}),q=je(e,["activeName","value"]),M=W(q.value??e.defaultValue??(o.default?(Ee=(Ae=Se(o.default())[0])==null?void 0:Ae.props)==null?void 0:Ee.name:null)),h=Zt(q,M),L={id:0},N=oe(()=>{if(!(!e.justifyContent||e.type==="card"))return{display:"flex",justifyContent:e.justifyContent}});Y(h,()=>{L.id=0,O(),ee(()=>{me()})});function H(){var a;const{value:t}=h;return t===null?null:(a=u.value)==null?void 0:a.querySelector(`[data-name="${t}"]`)}function le(t){if(e.type==="card")return;const{value:a}=x;if(!a)return;const n=a.style.opacity==="0";if(t){const d=`${i.value}-tabs-bar--disabled`,{barWidth:C}=e,$=b.value;if(t.dataset.disabled==="true"?a.classList.add(d):a.classList.remove(d),["top","bottom"].includes($)){if(S(["top","maxHeight","height"]),typeof C=="number"&&t.offsetWidth>=C){const R=Math.floor((t.offsetWidth-C)/2)+t.offsetLeft;a.style.left=`${R}px`,a.style.maxWidth=`${C}px`}else a.style.left=`${t.offsetLeft}px`,a.style.maxWidth=`${t.offsetWidth}px`;a.style.width="8192px",n&&(a.style.transition="none"),a.offsetWidth,n&&(a.style.transition="",a.style.opacity="1")}else{if(S(["left","maxWidth","width"]),typeof C=="number"&&t.offsetHeight>=C){const R=Math.floor((t.offsetHeight-C)/2)+t.offsetTop;a.style.top=`${R}px`,a.style.maxHeight=`${C}px`}else a.style.top=`${t.offsetTop}px`,a.style.maxHeight=`${t.offsetHeight}px`;a.style.height="8192px",n&&(a.style.transition="none"),a.offsetHeight,n&&(a.style.transition="",a.style.opacity="1")}}}function U(){if(e.type==="card")return;const{value:t}=x;t&&(t.style.opacity="0")}function S(t){const{value:a}=x;if(a)for(const n of t)a.style[n]=""}function O(){if(e.type==="card")return;const t=H();t?le(t):U()}function te(t,a,n,d){const C=t.getBoundingClientRect(),$=a.getBoundingClientRect(),R=n?"left":"top",j=n?"right":"bottom";let D=0;d?D=($[R]+$[j])/2-(C[R]+C[j])/2:$[R]<C[R]?D=$[R]-C[R]:$[j]>C[j]&&(D=$[j]-C[j]),D!==0&&t.scrollBy({[R]:D,behavior:"smooth"})}function me(){var n;const t=["top","bottom"].includes(b.value),a=H();if(a)if(t){const d=(n=E.value)==null?void 0:n.$el;if(!d)return;te(d,a,t,e.centerActiveTab)}else{const{value:d}=k;if(!d)return;te(d,a,t,e.centerActiveTab)}}const de=W(null);let xe=0,Z=null;function Ye(t){const a=de.value;if(a){xe=t.getBoundingClientRect().height;const n=`${xe}px`,d=()=>{a.style.height=n,a.style.maxHeight=n};Z?(d(),Z(),Z=null):Z=d}}function et(t){const a=de.value;if(a){const n=t.getBoundingClientRect().height,d=()=>{document.body.offsetHeight,a.style.maxHeight=`${n}px`,a.style.height=`${Math.max(xe,n)}px`};Z?(Z(),Z=null,d()):Z=d}}function tt(){const t=de.value;if(t){t.style.maxHeight="",t.style.height="";const{paneWrapperStyle:a}=e;if(typeof a=="string")t.style.cssText=a;else if(a){const{maxHeight:n,height:d}=a;n!==void 0&&(t.style.maxHeight=n),d!==void 0&&(t.style.height=d)}}}const ke={value:[]},Pe=W("next");function at(t){const a=h.value;let n="next";for(const d of ke.value){if(d===a)break;if(d===t){n="prev";break}}Pe.value=n,rt(t)}function rt(t){const{onActiveNameChange:a,onUpdateValue:n,"onUpdate:value":d}=e;a&&ue(a,t),n&&ue(n,t),d&&ue(d,t),M.value=t}function nt(t){const{onClose:a}=e;a&&ue(a,t)}function ot(t){if(["top","bottom"].includes(b.value)){const{value:a}=E;if(!a)return;const n=a.$el;if(!n)return;const d=n.offsetWidth,C=!!(c!=null&&c.value),$=t==="next"?d:-d;n.scrollBy({left:C?-$:$,behavior:"smooth"})}else{const{value:a}=k;if(!a)return;const n=a.offsetHeight,d=t==="next"?a.scrollTop+n:a.scrollTop-n;a.scrollTo({top:d,left:0,behavior:"smooth"})}}let ye=!0;function Ce(){const{value:t}=x;if(!t)return;ye&&(ye=!1);const a="transition-disabled";t.classList.add(a),O(),t.classList.remove(a)}const ae=W(null);function ce({transitionDisabled:t}){const a=u.value;if(!a)return;t&&a.classList.add("transition-disabled");const n=H();n&&ae.value&&(ae.value.style.width=`${n.offsetWidth}px`,ae.value.style.height=`${n.offsetHeight}px`,ae.value.style.transform=`translate(${n.offsetLeft}px, ${n.offsetTop}px)`,t&&ae.value.offsetWidth),t&&a.classList.remove("transition-disabled")}Y([h],()=>{e.type==="segment"&&ee(()=>{ce({transitionDisabled:!1})})}),Ze(()=>{e.type==="segment"&&ce({transitionDisabled:!0})});let Be=0;function it(t){var n;if(t.contentRect.width===0&&t.contentRect.height===0||Be===t.contentRect.width)return;Be=t.contentRect.width;const{type:a}=e;(a==="line"||a==="bar")&&(ye||(n=e.justifyContent)!=null&&n.startsWith("space"))&&Ce(),a!=="segment"&&be(_e())}const st=ze(it,64);function Le(){const{type:t}=e;t==="line"||t==="bar"?Ce():t==="segment"&&ce({transitionDisabled:!0})}Y([()=>e.justifyContent,()=>e.size],()=>{ee(()=>{(e.type==="line"||e.type==="bar")&&Ce()})}),Y([b,()=>c==null?void 0:c.value],()=>{ee(()=>{Le(),be(_e(),{instantly:!0})})}),Y(()=>e.type,()=>{ee(()=>{const t=z.value;t&&(t.classList.add("transition-disabled"),Le(),t.offsetWidth,t.classList.remove("transition-disabled"))})});const re=W(!1);function lt(t){var j;const{target:a,contentRect:{width:n,height:d}}=t,C=a.parentElement.parentElement.offsetWidth,$=a.parentElement.parentElement.offsetHeight,R=b.value;if(!re.value)R==="top"||R==="bottom"?C<n&&(re.value=!0):$<d&&(re.value=!0);else{const{value:D}=B;if(!D)return;R==="top"||R==="bottom"?C-n>D.$el.offsetWidth&&(re.value=!1):$-d>D.$el.offsetHeight&&(re.value=!1)}be(((j=E.value)==null?void 0:j.$el)||null)}const dt=ze(lt,64);function ct(){const{onAdd:t}=e;t&&t()}const we=W(!1);function _e(){var a;const t=b.value;return(t==="top"||t==="bottom"?(a=E.value)==null?void 0:a.$el:k.value)||null}function be(t,a={instantly:!1}){if(!t)return;const n=a.instantly?P.value:null;n&&n.classList.add("transition-disabled");const d=1,C=b.value;if(C==="top"||C==="bottom"){const{scrollLeft:$,scrollWidth:R,offsetWidth:j}=t,D=Math.abs($);V.value=D<=d,I.value=D+j>=R-d,we.value=j<R-d}else{const{scrollTop:$,scrollHeight:R,offsetHeight:j}=t;V.value=$<=d,I.value=$+j>=R-d,we.value=j<R-d}n&&(n.offsetWidth,n.classList.remove("transition-disabled"))}const bt=ze(t=>{be(t.target)},64);oa(Qe,{triggerRef:G(e,"trigger"),tabStyleRef:G(e,"tabStyle"),tabClassRef:G(e,"tabClass"),addTabStyleRef:G(e,"addTabStyle"),addTabClassRef:G(e,"addTabClass"),paneClassRef:G(e,"paneClass"),paneStyleRef:G(e,"paneStyle"),mergedClsPrefixRef:i,typeRef:G(e,"type"),closableRef:G(e,"closable"),valueRef:h,tabChangeIdRef:L,onBeforeLeaveRef:G(e,"onBeforeLeave"),activateTab:at,handleClose:nt,handleAdd:ct}),Qt(()=>{O(),me()}),Yt(()=>{const{value:t}=P;if(!t)return;const{value:a}=i,n=`${a}-tabs-nav-scroll-wrapper--shadow-start`,d=`${a}-tabs-nav-scroll-wrapper--shadow-end`;V.value?t.classList.remove(n):t.classList.add(n),I.value?t.classList.remove(d):t.classList.add(d)});const ft={syncBarPosition:()=>{O()},scrollToCurrentTab:()=>{me()}},ut=()=>{ce({transitionDisabled:!0})},We=oe(()=>{const{value:t}=Q,{type:a}=e,n=`${t}${{card:"Card",bar:"Bar",line:"Line",segment:"Segment"}[a]}`,{self:{barColor:d,closeIconColor:C,closeIconColorHover:$,closeIconColorPressed:R,tabColor:j,tabBorderColor:D,paneTextColor:pt,tabFontWeight:vt,tabBorderRadius:ht,tabFontWeightActive:gt,colorSegment:mt,fontWeightStrong:xt,tabColorSegment:yt,closeSize:Ct,closeIconSize:wt,closeColorHover:St,closeColorPressed:Rt,closeBorderRadius:Tt,[X("panePadding",t)]:fe,[X("tabPadding",n)]:zt,[X("tabPaddingVertical",n)]:$t,[X("tabGap",n)]:kt,[X("tabGap",`${n}Vertical`)]:Pt,[X("tabTextColor",a)]:Bt,[X("tabTextColorActive",a)]:Lt,[X("tabTextColorHover",a)]:_t,[X("tabTextColorDisabled",a)]:Wt,[X("tabFontSize",t)]:At},common:{cubicBezierEaseInOut:Et}}=v.value;return{"--n-bezier":Et,"--n-color-segment":mt,"--n-bar-color":d,"--n-tab-font-size":At,"--n-tab-text-color":Bt,"--n-tab-text-color-active":Lt,"--n-tab-text-color-disabled":Wt,"--n-tab-text-color-hover":_t,"--n-pane-text-color":pt,"--n-tab-border-color":D,"--n-tab-border-radius":ht,"--n-close-size":Ct,"--n-close-icon-size":wt,"--n-close-color-hover":St,"--n-close-color-pressed":Rt,"--n-close-border-radius":Tt,"--n-close-icon-color":C,"--n-close-icon-color-hover":$,"--n-close-icon-color-pressed":R,"--n-tab-color":j,"--n-tab-font-weight":vt,"--n-tab-font-weight-active":gt,"--n-tab-padding":zt,"--n-tab-padding-vertical":$t,"--n-tab-gap":kt,"--n-tab-gap-vertical":Pt,"--n-pane-padding-left":pe(fe,"left"),"--n-pane-padding-right":pe(fe,"right"),"--n-pane-padding-top":pe(fe,"top"),"--n-pane-padding-bottom":pe(fe,"bottom"),"--n-font-weight-strong":xt,"--n-tab-color-segment":yt}}),ne=f?qt("tabs",oe(()=>`${Q.value[0]}${e.type[0]}`),We,e):void 0;return{mergedClsPrefix:i,mergedValue:h,renderedNames:new Set,segmentCapsuleElRef:ae,tabsPaneWrapperRef:de,tabsElRef:u,selfElRef:z,barElRef:x,addTabInstRef:B,xScrollInstRef:E,scrollWrapperElRef:P,addTabFixed:re,tabWrapperStyle:N,handleNavResize:st,mergedSize:Q,handleScroll:bt,handleTabsResize:dt,cssVars:f?void 0:We,themeClass:ne==null?void 0:ne.themeClass,animationDirection:Pe,renderNameListRef:ke,yScrollElRef:k,handleSegmentResize:ut,onAnimationBeforeLeave:Ye,onAnimationEnter:et,onAnimationAfterEnter:tt,onRender:ne==null?void 0:ne.onRender,startReachedRef:V,endReachedRef:I,isOverflow:we,handleButtonClick:ot,mergedTheme:v,rtlEnabled:c,mergedPlacement:b,...ft}},render(){const{mergedClsPrefix:e,type:o,mergedPlacement:i,addTabFixed:f,addable:g,mergedSize:m,renderNameListRef:c,onRender:b,paneWrapperClass:v,paneWrapperStyle:u,startReachedRef:z,endReachedRef:x,isOverflow:P,showScrollButton:B,handleButtonClick:E,mergedTheme:k,rtlEnabled:V,$slots:{default:I,prefix:J,suffix:Q}}=this;b==null||b();const q=I?Se(I()).filter(S=>S.type.__TAB_PANE__===!0):[],M=I?Se(I()).filter(S=>S.type.__TAB__===!0):[],h=!M.length,L=o==="card",N=o==="segment",H=!L&&!N&&this.justifyContent;c.value=[];const le=()=>{const S=(s(),p("div",{style:ie(this.tabWrapperStyle),class:T(`${e}-tabs-wrapper`)},[H?y(()=>null):(s(),p("div",{key:1,class:T(`${e}-tabs-scroll-padding`),style:ie(i==="top"||i==="bottom"?{width:`${this.tabsPadding}px`}:{height:`${this.tabsPadding}px`})},null,6)),h?(s(),p(F,{key:2},[y(()=>q.map((O,te)=>(c.value.push(O.props.name),$e((s(),A(ge,he(O.props,{internalCreatedByPane:!0,internalLeftPadded:te!==0&&(!H||H==="center"||H==="start"||H==="end")}),Oe(O.children?{default:O.children.tab}:void 0),1040,["internalLeftPadded"]))))))],64)):(s(),p(F,{key:3},[y(()=>M.map((O,te)=>(c.value.push(O.props.name),$e(te!==0&&!H?Xe(O):O))))],64)),!f&&g&&L?(s(),p(F,{key:4},[y(()=>qe(g,(h?q.length:M.length)!==0))],64)):y(()=>null),H?y(()=>null):(s(),p("div",{key:7,class:T(`${e}-tabs-scroll-padding`),style:ie({width:`${this.tabsPadding}px`})},null,6)),L?y(()=>null):(s(),p("div",{key:9,ref:"barElRef",class:T(`${e}-tabs-bar`)},null,2))],6));return s(),p("div",{ref:"tabsElRef",class:T(`${e}-tabs-nav-scroll-content`)},[L&&g?(s(),A(Re,{key:0,onResize:this.handleTabsResize},{default:()=>S},1032,["onResize"])):(s(),p(F,{key:1},[y(()=>S)],64)),L?(s(),p("div",{key:2,class:T(`${e}-tabs-pad`)},null,2)):y(()=>null)],2)},U=N?"top":i;return s(),p("div",{ref:"selfElRef",class:T([`${e}-tabs`,this.themeClass,`${e}-tabs--${o}-type`,`${e}-tabs--${m}-size`,H&&`${e}-tabs--flex`,`${e}-tabs--${U}`,V&&`${e}-tabs--rtl`]),style:ie(this.cssVars)},[K("div",{class:T([`${e}-tabs-nav--${o}-type`,`${e}-tabs-nav--${U}`,`${e}-tabs-nav`])},[y(()=>Ie(J,S=>S&&(s(),p("div",{class:T(`${e}-tabs-nav__prefix`)},[y(()=>S)],2)))),N?(s(),A(Re,{key:0,onResize:this.handleSegmentResize},{default:()=>(s(),p("div",{class:T(`${e}-tabs-rail`),ref:"tabsElRef"},[K("div",{class:T(`${e}-tabs-capsule`),ref:"segmentCapsuleElRef"},[K("div",{class:T(`${e}-tabs-wrapper`)},[K("div",{class:T(`${e}-tabs-tab`)},null,2)],2)],2),h?(s(),p(F,{key:0},[y(()=>q.map((S,O)=>(c.value.push(S.props.name),s(),A(ge,he(S.props,{internalCreatedByPane:!0,internalLeftPadded:O!==0}),Oe(S.children?{default:S.children.tab}:void 0),1040,["internalLeftPadded"]))))],64)):(s(),p(F,{key:1},[y(()=>M.map((S,O)=>(c.value.push(S.props.name),O===0?S:Xe(S))))],64))],2))},1032,["onResize"])):(s(),p(F,{key:1},[y(()=>B&&P&&(s(),A(Ne,{mergedClsPrefix:e,type:"prev",vertical:U==="left"||U==="right",disabled:z,rtl:!!V,theme:k.peers.Button,themeOverrides:k.peerOverrides.Button,onClick:E},null,8,["mergedClsPrefix","vertical","disabled","rtl","theme","themeOverrides","onClick"]))),(s(),A(Re,{onResize:this.handleNavResize},{default:()=>(s(),p("div",{class:T(`${e}-tabs-nav-scroll-wrapper`),ref:"scrollWrapperElRef"},[["top","bottom"].includes(U)?(s(),A(ea,{key:0,ref:"xScrollInstRef",onScroll:this.handleScroll},{default:le},1032,["onScroll"])):(s(),p("div",{key:1,class:T(`${e}-tabs-nav-y-scroll`),onScroll:this.handleScroll,ref:"yScrollElRef"},[y(()=>le())],42,["onScroll"]))],2))},1032,["onResize"])),y(()=>B&&P&&(s(),A(Ne,{mergedClsPrefix:e,type:"next",vertical:U==="left"||U==="right",disabled:x,rtl:!!V,theme:k.peers.Button,themeOverrides:k.peerOverrides.Button,onClick:E},null,8,["mergedClsPrefix","vertical","disabled","rtl","theme","themeOverrides","onClick"])))],64)),f&&g&&L?(s(),p(F,{key:2},[y(()=>qe(g,!0))],64)):y(()=>null),y(()=>Ie(Q,S=>S&&(s(),p("div",{class:T(`${e}-tabs-nav__suffix`)},[y(()=>S)],2))))],2),y(()=>h&&(this.animated&&(U==="top"||U==="bottom")?(s(),p("div",{key:1,ref:"tabsPaneWrapperRef",style:ie(u),class:T([`${e}-tabs-pane-wrapper`,v])},[y(()=>Ue(q,this.mergedValue,this.renderedNames,this.onAnimationBeforeLeave,this.onAnimationEnter,this.onAnimationAfterEnter,this.animationDirection))],6)):Ue(q,this.mergedValue,this.renderedNames)))],6)}});function Ue(e,o,i,f,g,m,c){const b=[];return e.forEach(v=>{const{name:u,displayDirective:z,"display-directive":x}=v.props,P=E=>z===E||x===E,B=o===u;if(v.key!==void 0&&(v.key=u),B||P("show")||P("show:lazy")&&i.has(u)){i.has(u)||i.add(u);const E=!P("if");b.push(E?ta(v,[[aa,B]]):v)}}),c?(s(),A(ra,{name:`${c}-transition`,onBeforeLeave:f,onEnter:g,onAfterEnter:m},{default:()=>b},1032,["name","onBeforeLeave","onEnter","onAfterEnter"])):b}function qe(e,o){return s(),A(ge,{ref:"addTabInstRef",key:"__addable",name:"__addable",internalCreatedByPane:!0,internalAddable:!0,internalLeftPadded:o,disabled:typeof e=="object"&&e.disabled},null,8,["internalLeftPadded","disabled"])}function Xe(e){const o=na(e);return o.props?o.props.internalLeftPadded=!0:o.props={internalLeftPadded:!0},o}function $e(e){return Array.isArray(e.dynamicProps)?e.dynamicProps.includes("internalLeftPadded")||e.dynamicProps.push("internalLeftPadded"):e.dynamicProps=["internalLeftPadded"],e}const Aa={key:0,class:"cnt"},Ea={__name:"TabBar",props:{value:{type:String,required:!0},tabs:{type:Array,required:!0}},emits:["update:value"],setup(e){const o=e,i=W(null),f=W(null),g=W(!1);let m,c;function b(){g.value=m.scrollLeft+m.clientWidth<m.scrollWidth-2}function v(u){var B;const z=(B=i.value)==null?void 0:B.querySelector(".n-tabs-tab--active");if(!z)return;const x=z.getBoundingClientRect(),P=m.getBoundingClientRect();m.scrollBy({left:x.left-P.left-(P.width-x.width)/2,behavior:u})}return Ze(()=>{m=i.value.querySelector(".v-x-scroll"),m&&(m.addEventListener("scroll",b,{passive:!0}),c=new ResizeObserver(b),c.observe(m),v("auto"))}),ia(()=>c&&c.disconnect()),Y(()=>o.tabs.map(u=>u.join()).join(),()=>ee(()=>{var u;(u=f.value)==null||u.syncBarPosition(),m&&v("auto")})),Y(()=>o.value,()=>ee(()=>m&&v("smooth"))),(u,z)=>(s(),p("div",{ref_key:"el",ref:i,class:da(["tabbar",{fade:g.value}])},[sa(Fe(Wa),{ref_key:"inst",ref:f,value:e.value,type:"line","onUpdate:value":z[0]||(z[0]=x=>u.$emit("update:value",x))},{default:He(()=>[(s(!0),p(F,null,la(e.tabs,x=>(s(),A(Fe(ge),{key:x[0],name:x[0]},{default:He(()=>[ca(De(x[1]),1),x[2]!=null?(s(),p("span",Aa,De(x[2]),1)):ba("",!0)]),_:2},1032,["name"]))),128))]),_:1},8,["value"])],2))}},Ha=Gt(Ea,[["__scopeId","data-v-f202f0da"]]);export{Ha as T,ge as a,Wa as b};
