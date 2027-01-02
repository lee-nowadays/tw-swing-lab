import{f as No,g as jo,h as d,i as U,j as S,k as Re,m as j,u as ze,r as ao,n as b,p as m,C as Go,q as He,t as uo,v as Ne,w as bo,x as ne,y as Q,z as po,A as ho,D as qo,E as Yo,F as Jo,I as Qo,G as mo,H as Xo,W as Zo,J as We,K as et,L as ot,M as ye,N as tt,O as nt}from"./index-BHQgBkkf.js";import{_ as E,G as je,b as a,c as h,e as Z,m as re,P as Ue,h as K,g as I,M as io,a0 as rt,H as Se,v as Co,W as lt,i as at,ap as so,a3 as it,ae as st,S as Le,aq as fo,F as te,w as Ke,a2 as ct,N as dt,D as ut,ar as ht,a1 as bt,Y as ft,as as no,at as vt,au as gt,Q as pt,a6 as mt,a7 as Ct,a9 as vo,av as kt}from"./vue-7V5oMvr3.js";import{u as co}from"./index-CHKoCfiN.js";import{S as xt,u as wt}from"./Input-UA5DG5iw.js";import{u as yt,S as St,c as zt,a as Pt,f as Ft,p as ro,b as Tt}from"./utils-BBtydKcs.js";import{P as Rt}from"./Popover-uDhVQgJH.js";function Mt(e){const{textColor2:g,primaryColorHover:B,primaryColorPressed:x,primaryColor:c,infoColor:C,successColor:w,warningColor:r,errorColor:f,baseColor:T,borderColor:R,opacityDisabled:$,tagColor:L,closeIconColor:M,closeIconColorHover:F,closeIconColorPressed:l,borderRadiusSmall:z,fontSizeMini:A,fontSizeTiny:_,fontSizeSmall:q,fontSizeMedium:X,heightMini:V,heightTiny:O,heightSmall:u,heightMedium:W,closeColorHover:H,closeColorPressed:N,buttonColor2Hover:D,buttonColor2Pressed:P,fontWeightStrong:Y}=e;return{...jo,closeBorderRadius:z,heightTiny:V,heightSmall:O,heightMedium:u,heightLarge:W,borderRadius:z,opacityDisabled:$,fontSizeTiny:A,fontSizeSmall:_,fontSizeMedium:q,fontSizeLarge:X,fontWeightStrong:Y,textColorCheckable:g,textColorHoverCheckable:g,textColorPressedCheckable:g,textColorChecked:T,colorCheckable:"#0000",colorHoverCheckable:D,colorPressedCheckable:P,colorChecked:c,colorCheckedHover:B,colorCheckedPressed:x,border:`1px solid ${R}`,textColor:g,color:L,colorBordered:"rgb(250, 250, 252)",closeIconColor:M,closeIconColorHover:F,closeIconColorPressed:l,closeColorHover:H,closeColorPressed:N,borderPrimary:`1px solid ${E(c,{alpha:.3})}`,textColorPrimary:c,colorPrimary:E(c,{alpha:.12}),colorBorderedPrimary:E(c,{alpha:.1}),closeIconColorPrimary:c,closeIconColorHoverPrimary:c,closeIconColorPressedPrimary:c,closeColorHoverPrimary:E(c,{alpha:.12}),closeColorPressedPrimary:E(c,{alpha:.18}),borderInfo:`1px solid ${E(C,{alpha:.3})}`,textColorInfo:C,colorInfo:E(C,{alpha:.12}),colorBorderedInfo:E(C,{alpha:.1}),closeIconColorInfo:C,closeIconColorHoverInfo:C,closeIconColorPressedInfo:C,closeColorHoverInfo:E(C,{alpha:.12}),closeColorPressedInfo:E(C,{alpha:.18}),borderSuccess:`1px solid ${E(w,{alpha:.3})}`,textColorSuccess:w,colorSuccess:E(w,{alpha:.12}),colorBorderedSuccess:E(w,{alpha:.1}),closeIconColorSuccess:w,closeIconColorHoverSuccess:w,closeIconColorPressedSuccess:w,closeColorHoverSuccess:E(w,{alpha:.12}),closeColorPressedSuccess:E(w,{alpha:.18}),borderWarning:`1px solid ${E(r,{alpha:.35})}`,textColorWarning:r,colorWarning:E(r,{alpha:.15}),colorBorderedWarning:E(r,{alpha:.12}),closeIconColorWarning:r,closeIconColorHoverWarning:r,closeIconColorPressedWarning:r,closeColorHoverWarning:E(r,{alpha:.12}),closeColorPressedWarning:E(r,{alpha:.18}),borderError:`1px solid ${E(f,{alpha:.23})}`,textColorError:f,colorError:E(f,{alpha:.1}),colorBorderedError:E(f,{alpha:.08}),closeIconColorError:f,closeIconColorHoverError:f,closeIconColorPressedError:f,closeColorHoverError:E(f,{alpha:.12}),closeColorPressedError:E(f,{alpha:.18})}}const Ot={common:No,self:Mt};var It={color:Object,type:{type:String,default:"default"},round:Boolean,size:String,closable:Boolean,disabled:{type:Boolean,default:void 0}},Bt=d("tag",`
 --n-close-margin: var(--n-close-margin-top) var(--n-close-margin-right) var(--n-close-margin-bottom) var(--n-close-margin-left);
 white-space: nowrap;
 position: relative;
 box-sizing: border-box;
 cursor: default;
 display: inline-flex;
 align-items: center;
 flex-wrap: nowrap;
 padding: var(--n-padding);
 border-radius: var(--n-border-radius);
 color: var(--n-text-color);
 background-color: var(--n-color);
 transition: 
 border-color .3s var(--n-bezier),
 background-color .3s var(--n-bezier),
 color .3s var(--n-bezier),
 box-shadow .3s var(--n-bezier),
 opacity .3s var(--n-bezier);
 line-height: 1;
 height: var(--n-height);
 font-size: var(--n-font-size);
`,[U("strong",`
 font-weight: var(--n-font-weight-strong);
 `),S("border",`
 pointer-events: none;
 position: absolute;
 left: 0;
 right: 0;
 top: 0;
 bottom: 0;
 border-radius: inherit;
 border: var(--n-border);
 transition: border-color .3s var(--n-bezier);
 `),S("icon",`
 display: flex;
 margin: 0 4px 0 0;
 color: var(--n-text-color);
 transition: color .3s var(--n-bezier);
 font-size: var(--n-avatar-size-override);
 `),S("avatar",`
 display: flex;
 margin: 0 6px 0 0;
 `),S("close",`
 margin: var(--n-close-margin);
 transition:
 background-color .3s var(--n-bezier),
 color .3s var(--n-bezier);
 `),U("round",`
 padding: 0 calc(var(--n-height) / 3);
 border-radius: calc(var(--n-height) / 2);
 `,[S("icon",`
 margin: 0 4px 0 calc((var(--n-height) - 8px) / -2);
 `),S("avatar",`
 margin: 0 6px 0 calc((var(--n-height) - 8px) / -2);
 `),U("closable",`
 padding: 0 calc(var(--n-height) / 4) 0 calc(var(--n-height) / 3);
 `)]),U("icon, avatar",[U("round",`
 padding: 0 calc(var(--n-height) / 3) 0 calc(var(--n-height) / 2);
 `)]),U("disabled",`
 cursor: not-allowed !important;
 opacity: var(--n-opacity-disabled);
 `),U("checkable",`
 cursor: pointer;
 box-shadow: none;
 color: var(--n-text-color-checkable);
 background-color: var(--n-color-checkable);
 `,[Re("disabled",[j("&:hover","background-color: var(--n-color-hover-checkable);",[Re("checked","color: var(--n-text-color-hover-checkable);")]),j("&:active","background-color: var(--n-color-pressed-checkable);",[Re("checked","color: var(--n-text-color-pressed-checkable);")])]),U("checked",`
 color: var(--n-text-color-checked);
 background-color: var(--n-color-checked);
 `,[Re("disabled",[j("&:hover","background-color: var(--n-color-checked-hover);"),j("&:active","background-color: var(--n-color-checked-pressed);")])])])]);const $t=["onClick","onMouseenter","onMouseleave"],_t={...ze.props,...It,bordered:{type:Boolean,default:void 0},checked:Boolean,checkable:Boolean,strong:Boolean,triggerClickOnClose:Boolean,onClose:[Array,Function],onMouseenter:Function,onMouseleave:Function,"onUpdate:checked":Function,onUpdateChecked:Function,internalCloseFocusable:{type:Boolean,default:!0},internalCloseIsButtonTag:{type:Boolean,default:!0},onCheckedChange:Function},Dt=po("n-tag");var lo=je({name:"Tag",props:_t,slots:Object,setup(e){const g=I(null),{mergedBorderedRef:B,mergedClsPrefixRef:x,inlineThemeDisabled:c,mergedRtlRef:C,mergedComponentPropsRef:w}=He(e),r=K(()=>{var l,z;return e.size||((z=(l=w==null?void 0:w.value)==null?void 0:l.Tag)==null?void 0:z.size)||"medium"}),f=ze("Tag","-tag",Bt,Ot,e,x);rt(Dt,{roundRef:Se(e,"round")});function T(){if(!e.disabled&&e.checkable){const{checked:l,onCheckedChange:z,onUpdateChecked:A,"onUpdate:checked":_}=e;A&&A(!l),_&&_(!l),z&&z(!l)}}function R(l){if(e.triggerClickOnClose||l.stopPropagation(),!e.disabled){const{onClose:z}=e;z&&ne(z,l)}}const $={setTextContent(l){const{value:z}=g;z&&(z.textContent=l)}},L=uo("Tag",C,x),M=K(()=>{const{type:l,color:{color:z,textColor:A}={}}=e,_=r.value,{common:{cubicBezierEaseInOut:q},self:{padding:X,closeMargin:V,borderRadius:O,opacityDisabled:u,textColorCheckable:W,textColorHoverCheckable:H,textColorPressedCheckable:N,textColorChecked:D,colorCheckable:P,colorHoverCheckable:Y,colorPressedCheckable:de,colorChecked:fe,colorCheckedHover:ve,colorCheckedPressed:ae,closeBorderRadius:Pe,fontWeightStrong:ie,[Q("colorBordered",l)]:ge,[Q("closeSize",_)]:oe,[Q("closeIconSize",_)]:pe,[Q("fontSize",_)]:ue,[Q("height",_)]:me,[Q("color",l)]:Fe,[Q("textColor",l)]:Te,[Q("border",l)]:Ce,[Q("closeIconColor",l)]:he,[Q("closeIconColorHover",l)]:le,[Q("closeIconColorPressed",l)]:ee,[Q("closeColorHover",l)]:ke,[Q("closeColorPressed",l)]:se}}=f.value,xe=io(V);return{"--n-font-weight-strong":ie,"--n-avatar-size-override":`calc(${me} - 8px)`,"--n-bezier":q,"--n-border-radius":O,"--n-border":Ce,"--n-close-icon-size":pe,"--n-close-color-pressed":se,"--n-close-color-hover":ke,"--n-close-border-radius":Pe,"--n-close-icon-color":he,"--n-close-icon-color-hover":le,"--n-close-icon-color-pressed":ee,"--n-close-icon-color-disabled":he,"--n-close-margin-top":xe.top,"--n-close-margin-right":xe.right,"--n-close-margin-bottom":xe.bottom,"--n-close-margin-left":xe.left,"--n-close-size":oe,"--n-color":z||(B.value?ge:Fe),"--n-color-checkable":P,"--n-color-checked":fe,"--n-color-checked-hover":ve,"--n-color-checked-pressed":ae,"--n-color-hover-checkable":Y,"--n-color-pressed-checkable":de,"--n-font-size":ue,"--n-height":me,"--n-opacity-disabled":u,"--n-padding":X,"--n-text-color":A||Te,"--n-text-color-checkable":W,"--n-text-color-checked":D,"--n-text-color-hover-checkable":H,"--n-text-color-pressed-checkable":N}}),F=c?Ne("tag",K(()=>{let l="";const{type:z,color:{color:A,textColor:_}={}}=e;return l+=z[0],l+=r.value[0],A&&(l+=`a${bo(A)}`),_&&(l+=`b${bo(_)}`),B.value&&(l+="c"),l}),M,e):void 0;return{...$,rtlEnabled:L,mergedClsPrefix:x,contentRef:g,mergedBordered:B,handleClick:T,handleCloseClick:R,cssVars:c?void 0:M,themeClass:F==null?void 0:F.themeClass,onRender:F==null?void 0:F.onRender}},render(){const{mergedClsPrefix:e,rtlEnabled:g,closable:B,color:{borderColor:x}={},round:c,onRender:C,$slots:w}=this;C==null||C();const r=ao(w.avatar,T=>T&&(a(),h("div",{class:m(`${e}-tag__avatar`)},[b(()=>T)],2))),f=ao(w.icon,T=>T&&(a(),h("div",{class:m(`${e}-tag__icon`)},[b(()=>T)],2)));return a(),h("div",{class:m([`${e}-tag`,this.themeClass,{[`${e}-tag--rtl`]:g,[`${e}-tag--strong`]:this.strong,[`${e}-tag--disabled`]:this.disabled,[`${e}-tag--checkable`]:this.checkable,[`${e}-tag--checked`]:this.checkable&&this.checked,[`${e}-tag--round`]:c,[`${e}-tag--avatar`]:r,[`${e}-tag--icon`]:f,[`${e}-tag--closable`]:B}]),style:Ue(this.cssVars),onClick:this.handleClick,onMouseenter:this.onMouseenter,onMouseleave:this.onMouseleave},[b(()=>f||r),Z("span",{class:m(`${e}-tag__content`),ref:"contentRef"},[b(()=>{var T,R;return(R=(T=this.$slots).default)==null?void 0:R.call(T)})],2),!this.checkable&&B?(a(),re(Go,{key:0,clsPrefix:e,class:m(`${e}-tag__close`),disabled:this.disabled,onClick:this.handleCloseClick,focusable:this.internalCloseFocusable,round:c,isButtonTag:this.internalCloseIsButtonTag,absolute:!0},null,8,["clsPrefix","class","disabled","onClick","focusable","round","isButtonTag"])):b(()=>null),!this.checkable&&this.mergedBordered?(a(),h("div",{key:2,class:m(`${e}-tag__border`),style:Ue({borderColor:x})},null,6)):b(()=>null)],46,$t)}});function go(e){switch(typeof e){case"string":return e||void 0;case"number":return String(e);default:return}}var Et=()=>(()=>{const e=ho("75be776d8875fa17");return e[0]||(e[0]=Z("svg",{viewBox:"0 0 64 64",class:"check-icon"},[Z("path",{d:"M50.42,16.76L22.34,39.45l-8.1-11.46c-1.12-1.58-3.3-1.96-4.88-0.84c-1.58,1.12-1.95,3.3-0.84,4.88l10.26,14.51  c0.56,0.79,1.42,1.31,2.38,1.45c0.16,0.02,0.32,0.03,0.48,0.03c0.8,0,1.57-0.27,2.2-0.78l30.99-25.03c1.5-1.21,1.74-3.42,0.52-4.92  C54.13,15.78,51.93,15.55,50.42,16.76z"})],-1))})(),At=()=>(()=>{const e=ho("c6eed899356c8404");return e[0]||(e[0]=Z("svg",{viewBox:"0 0 100 100",class:"line-icon"},[Z("path",{d:"M80.2,55.5H21.4c-2.8,0-5.1-2.5-5.1-5.5l0,0c0-3,2.3-5.5,5.1-5.5h58.7c2.8,0,5.1,2.5,5.1,5.5l0,0C85.2,53.1,82.9,55.5,80.2,55.5z"})],-1))})(),Vt=j([d("checkbox",`
 font-size: var(--n-font-size);
 outline: none;
 cursor: pointer;
 display: inline-flex;
 flex-wrap: nowrap;
 align-items: flex-start;
 word-break: break-word;
 line-height: var(--n-size);
 --n-merged-color-table: var(--n-color-table);
 `,[U("show-label","line-height: var(--n-label-line-height);"),j("&:hover",[d("checkbox-box",[S("border","border: var(--n-border-checked);")])]),j("&:focus:not(:active)",[d("checkbox-box",[S("border",`
 border: var(--n-border-focus);
 box-shadow: var(--n-box-shadow-focus);
 `)])]),U("inside-table",[d("checkbox-box",`
 background-color: var(--n-merged-color-table);
 `)]),U("checked",[d("checkbox-box",`
 background-color: var(--n-color-checked);
 `,[d("checkbox-icon",[j(".check-icon",`
 opacity: 1;
 transform: scale(1);
 `)])])]),U("indeterminate",[d("checkbox-box",[d("checkbox-icon",[j(".check-icon",`
 opacity: 0;
 transform: scale(.5);
 `),j(".line-icon",`
 opacity: 1;
 transform: scale(1);
 `)])])]),U("checked, indeterminate",[j("&:focus:not(:active)",[d("checkbox-box",[S("border",`
 border: var(--n-border-checked);
 box-shadow: var(--n-box-shadow-focus);
 `)])]),d("checkbox-box",`
 background-color: var(--n-color-checked);
 border-left: 0;
 border-top: 0;
 `,[S("border",{border:"var(--n-border-checked)"})])]),U("disabled",{cursor:"not-allowed"},[U("checked",[d("checkbox-box",`
 background-color: var(--n-color-disabled-checked);
 `,[S("border",{border:"var(--n-border-disabled-checked)"}),d("checkbox-icon",[j(".check-icon, .line-icon",{fill:"var(--n-check-mark-color-disabled-checked)"})])])]),d("checkbox-box",`
 background-color: var(--n-color-disabled);
 `,[S("border",`
 border: var(--n-border-disabled);
 `),d("checkbox-icon",[j(".check-icon, .line-icon",`
 fill: var(--n-check-mark-color-disabled);
 `)])]),S("label",`
 color: var(--n-text-color-disabled);
 `)]),d("checkbox-box-wrapper",`
 position: relative;
 width: var(--n-size);
 flex-shrink: 0;
 flex-grow: 0;
 user-select: none;
 -webkit-user-select: none;
 `),d("checkbox-box",`
 position: absolute;
 left: 0;
 top: 50%;
 transform: translateY(-50%);
 height: var(--n-size);
 width: var(--n-size);
 display: inline-block;
 box-sizing: border-box;
 border-radius: var(--n-border-radius);
 background-color: var(--n-color);
 transition: background-color 0.3s var(--n-bezier);
 `,[S("border",`
 transition:
 border-color .3s var(--n-bezier),
 box-shadow .3s var(--n-bezier);
 border-radius: inherit;
 position: absolute;
 left: 0;
 right: 0;
 top: 0;
 bottom: 0;
 border: var(--n-border);
 `),d("checkbox-icon",`
 display: flex;
 align-items: center;
 justify-content: center;
 position: absolute;
 left: 1px;
 right: 1px;
 top: 1px;
 bottom: 1px;
 `,[j(".check-icon, .line-icon",`
 width: 100%;
 fill: var(--n-check-mark-color);
 opacity: 0;
 transform: scale(0.5);
 transform-origin: center;
 transition:
 fill 0.3s var(--n-bezier),
 transform 0.3s var(--n-bezier),
 opacity 0.3s var(--n-bezier),
 border-color 0.3s var(--n-bezier);
 `),qo({left:"1px",top:"1px"})])]),S("label",`
 color: var(--n-text-color);
 transition: color .3s var(--n-bezier);
 user-select: none;
 -webkit-user-select: none;
 padding: var(--n-label-padding);
 font-weight: var(--n-label-font-weight);
 `,[j("&:empty",{display:"none"})])]),Yo(d("checkbox",`
 --n-merged-color-table: var(--n-color-table-modal);
 `)),Jo(d("checkbox",`
 --n-merged-color-table: var(--n-color-table-popover);
 `))]);const Wt=["id"],Lt=["tabindex","aria-checked","aria-labelledby","onKeyup","onKeydown","onClick"],Kt={...ze.props,size:String,checked:{type:[Boolean,String,Number],default:void 0},defaultChecked:{type:[Boolean,String,Number],default:!1},value:[String,Number],disabled:{type:Boolean,default:void 0},indeterminate:Boolean,label:String,focusable:{type:Boolean,default:!0},checkedValue:{type:[Boolean,String,Number],default:!0},uncheckedValue:{type:[Boolean,String,Number],default:!1},"onUpdate:checked":[Function,Array],onUpdateChecked:[Function,Array],privateInsideTable:Boolean,onChange:[Function,Array]};var an=je({name:"Checkbox",props:Kt,setup(e){const g=at(Ut,null),B=I(null),{mergedClsPrefixRef:x,inlineThemeDisabled:c,mergedRtlRef:C,mergedComponentPropsRef:w}=He(e),r=I(e.defaultChecked),f=Se(e,"checked"),T=so(f,r),R=it(()=>{if(g){const u=g.valueSetRef.value;return u&&e.value!==void 0?u.has(e.value):!1}else return T.value===e.checkedValue}),$=mo(e,{mergedSize(u){var N,D;const{size:W}=e;if(W!==void 0)return W;if(g){const{value:P}=g.mergedSizeRef;if(P!==void 0)return P}if(u){const{mergedSize:P}=u;if(P!==void 0)return P.value}const H=(D=(N=w==null?void 0:w.value)==null?void 0:N.Checkbox)==null?void 0:D.size;return H||"medium"},mergedDisabled(u){const{disabled:W}=e;if(W!==void 0)return W;if(g){if(g.disabledRef.value)return!0;const{maxRef:{value:H},checkedCountRef:N}=g;if(H!==void 0&&N.value>=H&&!R.value)return!0;const{minRef:{value:D}}=g;if(D!==void 0&&N.value<=D&&R.value)return!0}return u?u.disabled.value:!1}}),{mergedDisabledRef:L,mergedSizeRef:M}=$,F=ze("Checkbox","-checkbox",Vt,Xo,e,x);function l(u){if(g&&e.value!==void 0)g.toggleCheckbox(!R.value,e.value);else{const{onChange:W,"onUpdate:checked":H,onUpdateChecked:N}=e,{nTriggerFormInput:D,nTriggerFormChange:P}=$,Y=R.value?e.uncheckedValue:e.checkedValue;H&&ne(H,Y,u),N&&ne(N,Y,u),W&&ne(W,Y,u),D(),P(),r.value=Y}}function z(u){L.value||l(u)}function A(u){if(!L.value)switch(u.key){case" ":case"Enter":l(u)}}function _(u){switch(u.key){case" ":u.preventDefault()}}const q={focus:()=>{var u;(u=B.value)==null||u.focus()},blur:()=>{var u;(u=B.value)==null||u.blur()}},X=uo("Checkbox",C,x),V=K(()=>{const{value:u}=M,{common:{cubicBezierEaseInOut:W},self:{borderRadius:H,color:N,colorChecked:D,colorDisabled:P,colorTableHeader:Y,colorTableHeaderModal:de,colorTableHeaderPopover:fe,checkMarkColor:ve,checkMarkColorDisabled:ae,border:Pe,borderFocus:ie,borderDisabled:ge,borderChecked:oe,boxShadowFocus:pe,textColor:ue,textColorDisabled:me,checkMarkColorDisabledChecked:Fe,colorDisabledChecked:Te,borderDisabledChecked:Ce,labelPadding:he,labelLineHeight:le,labelFontWeight:ee,[Q("fontSize",u)]:ke,[Q("size",u)]:se}}=F.value;return{"--n-label-line-height":le,"--n-label-font-weight":ee,"--n-size":se,"--n-bezier":W,"--n-border-radius":H,"--n-border":Pe,"--n-border-checked":oe,"--n-border-focus":ie,"--n-border-disabled":ge,"--n-border-disabled-checked":Ce,"--n-box-shadow-focus":pe,"--n-color":N,"--n-color-checked":D,"--n-color-table":Y,"--n-color-table-modal":de,"--n-color-table-popover":fe,"--n-color-disabled":P,"--n-color-disabled-checked":Te,"--n-text-color":ue,"--n-text-color-disabled":me,"--n-check-mark-color":ve,"--n-check-mark-color-disabled":ae,"--n-check-mark-color-disabled-checked":Fe,"--n-font-size":ke,"--n-label-padding":he}}),O=c?Ne("checkbox",K(()=>M.value[0]),V,e):void 0;return Object.assign($,q,{rtlEnabled:X,selfRef:B,mergedClsPrefix:x,mergedDisabled:L,renderedChecked:R,mergedTheme:F,labelId:st(),handleClick:z,handleKeyUp:A,handleKeyDown:_,cssVars:c?void 0:V,themeClass:O==null?void 0:O.themeClass,onRender:O==null?void 0:O.onRender})},render(){var F;const{$slots:e,renderedChecked:g,mergedDisabled:B,indeterminate:x,privateInsideTable:c,cssVars:C,labelId:w,label:r,mergedClsPrefix:f,focusable:T,handleKeyUp:R,handleKeyDown:$,handleClick:L}=this;(F=this.onRender)==null||F.call(this);const M=ao(e.default,l=>r||l?(a(),h("span",{key:1,class:m(`${f}-checkbox__label`),id:w},[b(()=>r||l)],10,Wt)):null);return(()=>{const l=ho("70be6e74cd27cb50");return a(),h("div",{ref:"selfRef",class:m([`${f}-checkbox`,this.themeClass,this.rtlEnabled&&`${f}-checkbox--rtl`,g&&`${f}-checkbox--checked`,B&&`${f}-checkbox--disabled`,x&&`${f}-checkbox--indeterminate`,c&&`${f}-checkbox--inside-table`,M&&`${f}-checkbox--show-label`]),tabindex:B||!T?void 0:0,role:"checkbox","aria-checked":x?"mixed":g,"aria-labelledby":w,style:Ue(C),onKeyup:R,onKeydown:$,onClick:L,onMousedown:l[0]||(l[0]=()=>{lt("selectstart",window,z=>{z.preventDefault()},{once:!0})})},[Z("div",{class:m(`${f}-checkbox-box-wrapper`)},[l[1]||(l[1]=b(" ",-1)),Z("div",{class:m(`${f}-checkbox-box`)},[Co(Qo,null,{default:()=>this.indeterminate?(a(),h("div",{key:"indeterminate",class:m(`${f}-checkbox-icon`)},[b(()=>At())],2)):(a(),h("div",{key:"check",class:m(`${f}-checkbox-icon`)},[b(()=>Et())],2))},1024),Z("div",{class:m(`${f}-checkbox-box__border`)},null,2)],2)],2),b(()=>M)],46,Lt)})()}});const Ut=po("n-checkbox-group");var Ht=j([d("base-selection",`
 --n-padding-single: var(--n-padding-single-top) var(--n-padding-single-right) var(--n-padding-single-bottom) var(--n-padding-single-left);
 --n-padding-multiple: var(--n-padding-multiple-top) var(--n-padding-multiple-right) var(--n-padding-multiple-bottom) var(--n-padding-multiple-left);
 position: relative;
 z-index: auto;
 box-shadow: none;
 width: 100%;
 max-width: 100%;
 display: inline-block;
 vertical-align: bottom;
 border-radius: var(--n-border-radius);
 min-height: var(--n-height);
 line-height: 1.5;
 font-size: var(--n-font-size);
 `,[d("base-loading",`
 color: var(--n-loading-color);
 `),d("base-selection-tags","min-height: var(--n-height);"),S("border, state-border",`
 position: absolute;
 left: 0;
 right: 0;
 top: 0;
 bottom: 0;
 pointer-events: none;
 border: var(--n-border);
 border-radius: inherit;
 transition:
 box-shadow .3s var(--n-bezier),
 border-color .3s var(--n-bezier);
 `),S("state-border",`
 z-index: 1;
 border-color: #0000;
 `),d("base-suffix",`
 cursor: pointer;
 position: absolute;
 top: 50%;
 transform: translateY(-50%);
 right: 10px;
 `,[S("arrow",`
 font-size: var(--n-arrow-size);
 color: var(--n-arrow-color);
 transition: color .3s var(--n-bezier);
 `)]),d("base-selection-overlay",`
 display: flex;
 align-items: center;
 white-space: nowrap;
 pointer-events: none;
 position: absolute;
 top: 0;
 right: 0;
 bottom: 0;
 left: 0;
 padding: var(--n-padding-single);
 transition: color .3s var(--n-bezier);
 `,[S("wrapper",`
 flex-basis: 0;
 flex-grow: 1;
 overflow: hidden;
 text-overflow: ellipsis;
 `)]),d("base-selection-placeholder",`
 color: var(--n-placeholder-color);
 `,[S("inner",`
 max-width: 100%;
 overflow: hidden;
 `)]),d("base-selection-tags",`
 cursor: pointer;
 outline: none;
 box-sizing: border-box;
 position: relative;
 z-index: auto;
 display: flex;
 padding: var(--n-padding-multiple);
 flex-wrap: wrap;
 align-items: center;
 width: 100%;
 vertical-align: bottom;
 background-color: var(--n-color);
 border-radius: inherit;
 transition:
 color .3s var(--n-bezier),
 box-shadow .3s var(--n-bezier),
 background-color .3s var(--n-bezier);
 `),d("base-selection-label",`
 height: var(--n-height);
 display: inline-flex;
 width: 100%;
 vertical-align: bottom;
 cursor: pointer;
 outline: none;
 z-index: auto;
 box-sizing: border-box;
 position: relative;
 transition:
 color .3s var(--n-bezier),
 box-shadow .3s var(--n-bezier),
 background-color .3s var(--n-bezier);
 border-radius: inherit;
 background-color: var(--n-color);
 align-items: center;
 `,[d("base-selection-input",`
 font-size: inherit;
 line-height: inherit;
 outline: none;
 cursor: pointer;
 box-sizing: border-box;
 border:none;
 width: 100%;
 padding: var(--n-padding-single);
 background-color: #0000;
 color: var(--n-text-color);
 transition: color .3s var(--n-bezier);
 caret-color: var(--n-caret-color);
 `,[S("content",`
 text-overflow: ellipsis;
 overflow: hidden;
 white-space: nowrap; 
 `)]),S("render-label",`
 color: var(--n-text-color);
 `)]),Re("disabled",[j("&:hover",[S("state-border",`
 box-shadow: var(--n-box-shadow-hover);
 border: var(--n-border-hover);
 `)]),U("focus",[S("state-border",`
 box-shadow: var(--n-box-shadow-focus);
 border: var(--n-border-focus);
 `)]),U("active",[S("state-border",`
 box-shadow: var(--n-box-shadow-active);
 border: var(--n-border-active);
 `),d("base-selection-label","background-color: var(--n-color-active);"),d("base-selection-tags","background-color: var(--n-color-active);")])]),U("disabled","cursor: not-allowed;",[S("arrow",`
 color: var(--n-arrow-color-disabled);
 `),d("base-selection-label",`
 cursor: not-allowed;
 background-color: var(--n-color-disabled);
 `,[d("base-selection-input",`
 cursor: not-allowed;
 color: var(--n-text-color-disabled);
 `),S("render-label",`
 color: var(--n-text-color-disabled);
 `)]),d("base-selection-tags",`
 cursor: not-allowed;
 background-color: var(--n-color-disabled);
 `),d("base-selection-placeholder",`
 cursor: not-allowed;
 color: var(--n-placeholder-color-disabled);
 `)]),d("base-selection-input-tag",`
 height: calc(var(--n-height) - 6px);
 line-height: calc(var(--n-height) - 6px);
 outline: none;
 display: none;
 position: relative;
 margin-bottom: 3px;
 max-width: 100%;
 vertical-align: bottom;
 `,[S("input",`
 font-size: inherit;
 font-family: inherit;
 min-width: 1px;
 padding: 0;
 background-color: #0000;
 outline: none;
 border: none;
 max-width: 100%;
 overflow: hidden;
 width: 1em;
 line-height: inherit;
 cursor: pointer;
 color: var(--n-text-color);
 caret-color: var(--n-caret-color);
 `),S("mirror",`
 position: absolute;
 left: 0;
 top: 0;
 white-space: pre;
 visibility: hidden;
 user-select: none;
 -webkit-user-select: none;
 opacity: 0;
 `)]),["warning","error"].map(e=>U(`${e}-status`,[S("state-border",`border: var(--n-border-${e});`),Re("disabled",[j("&:hover",[S("state-border",`
 box-shadow: var(--n-box-shadow-hover-${e});
 border: var(--n-border-hover-${e});
 `)]),U("active",[S("state-border",`
 box-shadow: var(--n-box-shadow-active-${e});
 border: var(--n-border-active-${e});
 `),d("base-selection-label",`background-color: var(--n-color-active-${e});`),d("base-selection-tags",`background-color: var(--n-color-active-${e});`)]),U("focus",[S("state-border",`
 box-shadow: var(--n-box-shadow-focus-${e});
 border: var(--n-border-focus-${e});
 `)])])]))]),d("base-selection-popover",`
 margin-bottom: -3px;
 display: flex;
 flex-wrap: wrap;
 margin-right: -8px;
 `),d("base-selection-tag-wrapper",`
 max-width: 100%;
 display: inline-flex;
 padding: 0 7px 3px 0;
 `,[j("&:last-child","padding-right: 0;"),d("tag",`
 font-size: 14px;
 max-width: 100%;
 `,[S("content",`
 line-height: 1.25;
 text-overflow: ellipsis;
 overflow: hidden;
 `)])])]);const Nt=["disabled","value","autofocus","onBlur","onFocus","onKeydown","onInput","onCompositionstart","onCompositionend"],jt=["tabindex"],Gt=["title"],qt=["value","readonly","disabled","autofocus","onFocus","onBlur","onInput","onCompositionstart","onCompositionend"],Yt=["tabindex"],Jt=["onClick","onMouseenter","onMouseleave","onKeydown","onFocusin","onFocusout","onMousedown"];var Qt=je({name:"InternalSelection",props:{...ze.props,clsPrefix:{type:String,required:!0},bordered:{type:Boolean,default:void 0},active:Boolean,pattern:{type:String,default:""},placeholder:String,selectedOption:{type:Object,default:null},selectedOptions:{type:Array,default:null},labelField:{type:String,default:"label"},valueField:{type:String,default:"value"},multiple:Boolean,filterable:Boolean,clearable:Boolean,disabled:Boolean,size:{type:String,default:"medium"},loading:Boolean,autofocus:Boolean,showArrow:{type:Boolean,default:!0},inputProps:Object,focused:Boolean,renderTag:Function,onKeydown:Function,onClick:Function,onBlur:Function,onFocus:Function,onDeleteOption:Function,maxTagCount:[String,Number],ellipsisTagPopoverProps:Object,onClear:Function,onPatternInput:Function,onPatternFocus:Function,onPatternBlur:Function,renderLabel:Function,status:String,inlineThemeDisabled:Boolean,ignoreComposition:{type:Boolean,default:!0},onResize:Function},setup(e){const{mergedClsPrefixRef:g,mergedRtlRef:B}=He(e),x=uo("InternalSelection",B,g),c=I(null),C=I(null),w=I(null),r=I(null),f=I(null),T=I(null),R=I(null),$=I(null),L=I(null),M=I(null),F=I(!1),l=I(!1),z=I(!1),A=ze("InternalSelection","-internal-selection",Ht,et,e,Se(e,"clsPrefix")),_=K(()=>e.clearable&&!e.disabled&&(z.value||e.active)),q=K(()=>e.selectedOption?e.renderTag?e.renderTag({option:e.selectedOption,handleClose:()=>{}}):e.renderLabel?e.renderLabel(e.selectedOption,!0):We(e.selectedOption[e.labelField],e.selectedOption,!0):e.placeholder),X=K(()=>{const t=e.selectedOption;if(t)return t[e.labelField]}),V=K(()=>e.multiple?!!(Array.isArray(e.selectedOptions)&&e.selectedOptions.length):e.selectedOption!==null);function O(){var i;const{value:t}=c;if(t){const{value:J}=C;J&&(J.style.width=`${t.offsetWidth}px`,e.maxTagCount!=="responsive"&&((i=L.value)==null||i.sync({showAllItemsBeforeCalculate:!1})))}}function u(){const{value:t}=M;t&&(t.style.display="none")}function W(){const{value:t}=M;t&&(t.style.display="inline-block")}Ke(Se(e,"active"),t=>{t||u()}),Ke(Se(e,"pattern"),()=>{e.multiple&&ct(O)});function H(t){const{onFocus:i}=e;i&&i(t)}function N(t){const{onBlur:i}=e;i&&i(t)}function D(t){const{onDeleteOption:i}=e;i&&i(t)}function P(t){const{onClear:i}=e;i&&i(t)}function Y(t){const{onPatternInput:i}=e;i&&i(t)}function de(t){var i;(!t.relatedTarget||!((i=w.value)!=null&&i.contains(t.relatedTarget)))&&H(t)}function fe(t){var i;(i=w.value)!=null&&i.contains(t.relatedTarget)||N(t)}function ve(t){P(t)}function ae(){z.value=!0}function Pe(){z.value=!1}function ie(t){!e.active||!e.filterable||t.target!==C.value&&t.preventDefault()}function ge(t){D(t)}const oe=I(!1);function pe(t){if(t.key==="Backspace"&&!oe.value&&!e.pattern.length){const{selectedOptions:i}=e;i!=null&&i.length&&ge(i[i.length-1])}}let ue=null;function me(t){const{value:i}=c;i&&(i.textContent=t.target.value,O()),e.ignoreComposition&&oe.value?ue=t:Y(t)}function Fe(){oe.value=!0}function Te(){oe.value=!1,e.ignoreComposition&&Y(ue),ue=null}function Ce(t){var i;l.value=!0,(i=e.onPatternFocus)==null||i.call(e,t)}function he(t){var i;l.value=!1,(i=e.onPatternBlur)==null||i.call(e,t)}function le(){var t,i;if(e.filterable)l.value=!1,(t=T.value)==null||t.blur(),(i=C.value)==null||i.blur();else if(e.multiple){const{value:J}=r;J==null||J.blur()}else{const{value:J}=f;J==null||J.blur()}}function ee(){var t,i,J;e.filterable?(l.value=!1,(t=T.value)==null||t.focus()):e.multiple?(i=r.value)==null||i.focus():(J=f.value)==null||J.focus()}function ke(){const{value:t}=C;t&&(W(),t.focus())}function se(){const{value:t}=C;t&&t.blur()}function xe(t){const{value:i}=R;i&&i.setTextContent(`+${t}`)}function Ge(){const{value:t}=$;return t}function qe(){return C.value}let Me=null;function Oe(){Me!==null&&window.clearTimeout(Me)}function Ye(){e.active||(Oe(),Me=window.setTimeout(()=>{V.value&&(F.value=!0)},100))}function Je(){Oe()}function Qe(t){t||(Oe(),F.value=!1)}Ke(V,t=>{t||(F.value=!1)}),dt(()=>{ut(()=>{const t=T.value;t&&(e.disabled?t.removeAttribute("tabindex"):t.tabIndex=l.value?-1:0)})}),yt(w,e.onResize);const{inlineThemeDisabled:Ie}=e,Be=K(()=>{const{size:t}=e,{common:{cubicBezierEaseInOut:i},self:{fontWeight:J,borderRadius:Xe,color:Ze,placeholderColor:eo,textColor:$e,paddingSingle:_e,paddingMultiple:De,caretColor:oo,colorDisabled:to,textColorDisabled:Ee,placeholderColorDisabled:we,colorActive:o,boxShadowFocus:n,boxShadowActive:s,boxShadowHover:k,border:v,borderFocus:p,borderHover:y,borderActive:G,arrowColor:ce,arrowColorDisabled:ko,loadingColor:xo,colorActiveWarning:wo,boxShadowFocusWarning:yo,boxShadowActiveWarning:So,boxShadowHoverWarning:zo,borderWarning:Po,borderFocusWarning:Fo,borderHoverWarning:To,borderActiveWarning:Ro,colorActiveError:Mo,boxShadowFocusError:Oo,boxShadowActiveError:Io,boxShadowHoverError:Bo,borderError:$o,borderFocusError:_o,borderHoverError:Do,borderActiveError:Eo,clearColor:Ao,clearColorHover:Vo,clearColorPressed:Wo,clearSize:Lo,arrowSize:Ko,[Q("height",t)]:Uo,[Q("fontSize",t)]:Ho}}=A.value,Ae=io(_e),Ve=io(De);return{"--n-bezier":i,"--n-border":v,"--n-border-active":G,"--n-border-focus":p,"--n-border-hover":y,"--n-border-radius":Xe,"--n-box-shadow-active":s,"--n-box-shadow-focus":n,"--n-box-shadow-hover":k,"--n-caret-color":oo,"--n-color":Ze,"--n-color-active":o,"--n-color-disabled":to,"--n-font-size":Ho,"--n-height":Uo,"--n-padding-single-top":Ae.top,"--n-padding-multiple-top":Ve.top,"--n-padding-single-right":Ae.right,"--n-padding-multiple-right":Ve.right,"--n-padding-single-left":Ae.left,"--n-padding-multiple-left":Ve.left,"--n-padding-single-bottom":Ae.bottom,"--n-padding-multiple-bottom":Ve.bottom,"--n-placeholder-color":eo,"--n-placeholder-color-disabled":we,"--n-text-color":$e,"--n-text-color-disabled":Ee,"--n-arrow-color":ce,"--n-arrow-color-disabled":ko,"--n-loading-color":xo,"--n-color-active-warning":wo,"--n-box-shadow-focus-warning":yo,"--n-box-shadow-active-warning":So,"--n-box-shadow-hover-warning":zo,"--n-border-warning":Po,"--n-border-focus-warning":Fo,"--n-border-hover-warning":To,"--n-border-active-warning":Ro,"--n-color-active-error":Mo,"--n-box-shadow-focus-error":Oo,"--n-box-shadow-active-error":Io,"--n-box-shadow-hover-error":Bo,"--n-border-error":$o,"--n-border-focus-error":_o,"--n-border-hover-error":Do,"--n-border-active-error":Eo,"--n-clear-size":Lo,"--n-clear-color":Ao,"--n-clear-color-hover":Vo,"--n-clear-color-pressed":Wo,"--n-arrow-size":Ko,"--n-font-weight":J}}),be=Ie?Ne("internal-selection",K(()=>e.size[0]),Be,e):void 0;return{mergedTheme:A,mergedClearable:_,mergedClsPrefix:g,rtlEnabled:x,patternInputFocused:l,filterablePlaceholder:q,label:X,selected:V,showTagsPanel:F,isComposing:oe,counterRef:R,counterWrapperRef:$,patternInputMirrorRef:c,patternInputRef:C,selfRef:w,multipleElRef:r,singleElRef:f,patternInputWrapperRef:T,overflowRef:L,inputTagElRef:M,handleMouseDown:ie,handleFocusin:de,handleClear:ve,handleMouseEnter:ae,handleMouseLeave:Pe,handleDeleteOption:ge,handlePatternKeyDown:pe,handlePatternInputInput:me,handlePatternInputBlur:he,handlePatternInputFocus:Ce,handleMouseEnterCounter:Ye,handleMouseLeaveCounter:Je,handleFocusout:fe,handleCompositionEnd:Te,handleCompositionStart:Fe,onPopoverUpdateShow:Qe,focus:ee,focusInput:ke,blur:le,blurInput:se,updateCounter:xe,getCounter:Ge,getTail:qe,renderLabel:e.renderLabel,cssVars:Ie?void 0:Be,themeClass:be==null?void 0:be.themeClass,onRender:be==null?void 0:be.onRender}},render(){const{status:e,multiple:g,size:B,disabled:x,filterable:c,maxTagCount:C,bordered:w,clsPrefix:r,ellipsisTagPopoverProps:f,onRender:T,renderTag:R,renderLabel:$}=this;T==null||T();const L=C==="responsive",M=typeof C=="number",F=L||M,l=(a(),re(Zo,null,{default:()=>(a(),re(xt,{clsPrefix:r,loading:this.loading,showArrow:this.showArrow,showClear:this.mergedClearable&&this.selected,onClear:this.handleClear},{default:()=>{var A,_;return(_=(A=this.$slots).arrow)==null?void 0:_.call(A)}},1032,["clsPrefix","loading","showArrow","showClear","onClear"]))},1024));let z;if(g){const{labelField:A}=this,_=P=>(a(),h("div",{class:m(`${r}-base-selection-tag-wrapper`),key:P.value},[R?(a(),h(te,{key:0},[b(()=>R({option:P,handleClose:()=>{this.handleDeleteOption(P)}}))],64)):(a(),re(lo,{key:1,size:B,closable:!P.disabled,disabled:x,onClose:()=>{this.handleDeleteOption(P)},internalCloseIsButtonTag:!1,internalCloseFocusable:!1},{default:()=>$?$(P,!0):We(P[A],P,!0)},1032,["size","closable","disabled","onClose"]))],2)),q=()=>(M?this.selectedOptions.slice(0,C):this.selectedOptions).map(_),X=c?(a(),h("div",{class:m(`${r}-base-selection-input-tag`),ref:"inputTagElRef",key:"__input-tag__"},[Z("input",Le(this.inputProps,{ref:"patternInputRef",tabindex:-1,disabled:x,value:this.pattern,autofocus:this.autofocus,class:`${r}-base-selection-input-tag__input`,onBlur:this.handlePatternInputBlur,onFocus:this.handlePatternInputFocus,onKeydown:this.handlePatternKeyDown,onInput:this.handlePatternInputInput,onCompositionstart:this.handleCompositionStart,onCompositionend:this.handleCompositionEnd}),null,16,Nt),Z("span",{ref:"patternInputMirrorRef",class:m(`${r}-base-selection-input-tag__mirror`)},[b(()=>this.pattern)],2)],2)):null,V=L?()=>(a(),h("div",{class:m(`${r}-base-selection-tag-wrapper`),ref:"counterWrapperRef"},[(a(),re(lo,{size:B,ref:"counterRef",onMouseenter:this.handleMouseEnterCounter,onMouseleave:this.handleMouseLeaveCounter,disabled:x},null,8,["size","onMouseenter","onMouseleave","disabled"]))],2)):void 0;let O;if(M){const P=this.selectedOptions.length-C;P>0&&(O=(Y=>(a(),h("div",{class:m(`${r}-base-selection-tag-wrapper`),key:"__counter__"},[(a(),re(lo,{size:B,ref:"counterRef",onMouseenter:this.handleMouseEnterCounter,disabled:x},{default:()=>`+${P}`},1032,["size","onMouseenter","disabled"]))],2)))())}const u=L?c?(a(),re(fo,{key:3,ref:"overflowRef",updateCounter:this.updateCounter,getCounter:this.getCounter,getTail:this.getTail,style:{width:"100%",display:"flex",overflow:"hidden"}},{default:q,counter:V,tail:()=>X},1032,["updateCounter","getCounter","getTail"])):(a(),re(fo,{key:4,ref:"overflowRef",updateCounter:this.updateCounter,getCounter:this.getCounter,style:{width:"100%",display:"flex",overflow:"hidden"}},{default:q,counter:V},1032,["updateCounter","getCounter"])):M&&O?q().concat(O):q(),W=F?()=>(a(),h("div",{class:m(`${r}-base-selection-popover`)},[L?(a(),h(te,{key:0},[b(()=>q())],64)):(a(),h(te,{key:1},[b(()=>this.selectedOptions.map(_))],64))],2)):void 0,H=F?{show:this.showTagsPanel,trigger:"hover",overlap:!0,placement:"top",width:"trigger",onUpdateShow:this.onPopoverUpdateShow,theme:this.mergedTheme.peers.Popover,themeOverrides:this.mergedTheme.peerOverrides.Popover,...f}:null,N=!this.selected&&(!this.active||!this.pattern&&!this.isComposing)?(a(),h("div",{key:5,class:m(`${r}-base-selection-placeholder ${r}-base-selection-overlay`)},[Z("div",{class:m(`${r}-base-selection-placeholder__inner`)},[b(()=>this.placeholder)],2)],2)):null,D=c?(a(),h("div",{key:6,ref:"patternInputWrapperRef",class:m(`${r}-base-selection-tags`)},[b(()=>u),L?b(()=>null):(a(),h(te,{key:1},[b(()=>X)],64)),b(()=>l)],2)):(a(),h("div",{key:7,ref:"multipleElRef",class:m(`${r}-base-selection-tags`),tabindex:x?void 0:0},[b(()=>u),b(()=>l)],10,jt));z=(P=>(a(),h(te,{key:8},[F?(a(),re(Rt,Le({key:0},H,{scrollable:!0,style:"max-height: calc(var(--v-target-height) * 6.6);"}),{trigger:()=>D,default:W},1040)):(a(),h(te,{key:1},[b(()=>D)],64)),b(()=>N)],64)))()}else if(c){const A=this.pattern||this.isComposing,_=this.active?!A:!this.selected,q=this.active?!1:this.selected;z=(X=>(a(),h("div",{key:9,ref:"patternInputWrapperRef",class:m(`${r}-base-selection-label`),title:this.patternInputFocused?void 0:go(this.label)},[Z("input",Le(this.inputProps,{ref:"patternInputRef",class:`${r}-base-selection-input`,value:this.active?this.pattern:"",placeholder:"",readonly:x,disabled:x,tabindex:-1,autofocus:this.autofocus,onFocus:this.handlePatternInputFocus,onBlur:this.handlePatternInputBlur,onInput:this.handlePatternInputInput,onCompositionstart:this.handleCompositionStart,onCompositionend:this.handleCompositionEnd}),null,16,qt),q?(a(),h("div",{class:m(`${r}-base-selection-label__render-label ${r}-base-selection-overlay`),key:"input"},[Z("div",{class:m(`${r}-base-selection-overlay__wrapper`)},[R?(a(),h(te,{key:0},[b(()=>R({option:this.selectedOption,handleClose:()=>{}}))],64)):(a(),h(te,{key:1},[$?(a(),h(te,{key:0},[b(()=>$(this.selectedOption,!0))],64)):(a(),h(te,{key:1},[b(()=>We(this.label,this.selectedOption,!0))],64))],64))],2)],2)):b(()=>null),_?(a(),h("div",{class:m(`${r}-base-selection-placeholder ${r}-base-selection-overlay`),key:"placeholder"},[Z("div",{class:m(`${r}-base-selection-overlay__wrapper`)},[b(()=>this.filterablePlaceholder)],2)],2)):b(()=>null),b(()=>l)],10,Gt)))()}else z=(A=>(a(),h("div",{key:10,ref:"singleElRef",class:m(`${r}-base-selection-label`),tabindex:this.disabled?void 0:0},[this.label!==void 0?(a(),h("div",{class:m(`${r}-base-selection-input`),title:go(this.label),key:"input"},[Z("div",{class:m(`${r}-base-selection-input__content`)},[R?(a(),h(te,{key:0},[b(()=>R({option:this.selectedOption,handleClose:()=>{}}))],64)):(a(),h(te,{key:1},[$?(a(),h(te,{key:0},[b(()=>$(this.selectedOption,!0))],64)):(a(),h(te,{key:1},[b(()=>We(this.label,this.selectedOption,!0))],64))],64))],2)],10,["title"])):(a(),h("div",{class:m(`${r}-base-selection-placeholder ${r}-base-selection-overlay`),key:"placeholder"},[Z("div",{class:m(`${r}-base-selection-placeholder__inner`)},[b(()=>this.placeholder)],2)],2)),b(()=>l)],10,Yt)))();return a(),h("div",{ref:"selfRef",class:m([`${r}-base-selection`,this.rtlEnabled&&`${r}-base-selection--rtl`,this.themeClass,e&&`${r}-base-selection--${e}-status`,{[`${r}-base-selection--active`]:this.active,[`${r}-base-selection--selected`]:this.selected||this.active&&this.pattern,[`${r}-base-selection--disabled`]:this.disabled,[`${r}-base-selection--multiple`]:this.multiple,[`${r}-base-selection--focus`]:this.focused}]),style:Ue(this.cssVars),onClick:this.onClick,onMouseenter:this.handleMouseEnter,onMouseleave:this.handleMouseLeave,onKeydown:this.onKeydown,onFocusin:this.handleFocusin,onFocusout:this.handleFocusout,onMousedown:this.handleMouseDown},[b(()=>z),w?(a(),h("div",{key:0,class:m(`${r}-base-selection__border`)},null,2)):b(()=>null),w?(a(),h("div",{key:2,class:m(`${r}-base-selection__state-border`)},null,2)):b(()=>null)],46,Jt)}}),Xt=j([d("select",`
 z-index: auto;
 outline: none;
 width: 100%;
 position: relative;
 font-weight: var(--n-font-weight);
 `),d("select-menu",`
 margin: 4px 0;
 box-shadow: var(--n-menu-box-shadow);
 `,[ot({originalTransition:"background-color .3s var(--n-bezier), box-shadow .3s var(--n-bezier)"})])]);const Zt={...ze.props,to:co.propTo,bordered:{type:Boolean,default:void 0},clearable:Boolean,clearCreatedOptionsOnClear:{type:Boolean,default:!0},clearFilterAfterSelect:{type:Boolean,default:!0},options:{type:Array,default:()=>[]},defaultValue:{type:[String,Number,Array],default:null},keyboard:{type:Boolean,default:!0},value:[String,Number,Array],placeholder:String,menuProps:Object,multiple:Boolean,size:String,menuSize:{type:String},filterable:Boolean,disabled:{type:Boolean,default:void 0},remote:Boolean,loading:Boolean,filter:Function,placement:{type:String,default:"bottom-start"},widthMode:{type:String,default:"trigger"},tag:Boolean,onCreate:Function,fallbackOption:{type:[Function,Boolean],default:void 0},show:{type:Boolean,default:void 0},showArrow:{type:Boolean,default:!0},maxTagCount:[Number,String],ellipsisTagPopoverProps:Object,consistentMenuWidth:{type:Boolean,default:!0},virtualScroll:{type:Boolean,default:!0},labelField:{type:String,default:"label"},valueField:{type:String,default:"value"},childrenField:{type:String,default:"children"},renderLabel:Function,renderOption:Function,renderTag:Function,"onUpdate:value":[Function,Array],inputProps:Object,nodeProps:Function,ignoreComposition:{type:Boolean,default:!0},showOnFocus:Boolean,onUpdateValue:[Function,Array],onBlur:[Function,Array],onClear:[Function,Array],onFocus:[Function,Array],onScroll:[Function,Array],onSearch:[Function,Array],onUpdateShow:[Function,Array],"onUpdate:show":[Function,Array],displayDirective:{type:String,default:"show"},resetMenuOnOptionsChange:{type:Boolean,default:!0},status:String,showCheckmark:{type:Boolean,default:!0},scrollbarProps:Object,onChange:[Function,Array],items:Array};var sn=je({name:"Select",props:Zt,slots:Object,setup(e){const{mergedClsPrefixRef:g,mergedBorderedRef:B,namespaceRef:x,inlineThemeDisabled:c,mergedComponentPropsRef:C}=He(e),w=ze("Select","-select",Xt,tt,e,g),r=I(e.defaultValue),f=Se(e,"value"),T=so(f,r),R=I(!1),$=I(""),L=vt(e,["items","options"]),M=I([]),F=I([]),l=K(()=>F.value.concat(M.value).concat(L.value)),z=K(()=>{const{filter:o}=e;if(o)return o;const{labelField:n,valueField:s}=e;return(k,v)=>{if(!v)return!1;const p=v[n];if(typeof p=="string")return ro(k,p);const y=v[s];return typeof y=="string"?ro(k,y):typeof y=="number"?ro(k,String(y)):!1}}),A=K(()=>{if(e.remote)return L.value;{const{value:o}=l,{value:n}=$;return!n.length||!e.filterable?o:Ft(o,z.value,n,e.childrenField)}}),_=K(()=>{const{valueField:o,childrenField:n}=e,s=Tt(o,n);return zt(A.value,s)}),q=K(()=>Pt(l.value,e.valueField,e.childrenField)),X=I(!1),V=so(Se(e,"show"),X),O=I(null),u=I(null),W=I(null),{localeRef:H}=wt("Select"),N=K(()=>e.placeholder??H.value.placeholder),D=[],P=I(new Map),Y=K(()=>{const{fallbackOption:o}=e;if(o===void 0){const{labelField:n,valueField:s}=e;return k=>({[n]:String(k),[s]:k})}return o===!1?!1:n=>Object.assign(o(n),{value:n})});function de(o){const n=e.remote,{value:s}=P,{value:k}=q,{value:v}=Y,p=[];return o.forEach(y=>{if(k.has(y))p.push(k.get(y));else if(n&&s.has(y))p.push(s.get(y));else if(v){const G=v(y);G&&p.push(G)}}),p}const fe=K(()=>{if(e.multiple){const{value:o}=T;return Array.isArray(o)?de(o):[]}return null}),ve=K(()=>{const{value:o}=T;return!e.multiple&&!Array.isArray(o)?o===null?null:de([o])[0]||null:null}),ae=mo(e,{mergedSize:o=>{var v,p;const{size:n}=e;if(n)return n;const{mergedSize:s}=o||{};if(s!=null&&s.value)return s.value;const k=(p=(v=C==null?void 0:C.value)==null?void 0:v.Select)==null?void 0:p.size;return k||"medium"}}),{mergedSizeRef:Pe,mergedDisabledRef:ie,mergedStatusRef:ge}=ae;function oe(o,n){const{onChange:s,"onUpdate:value":k,onUpdateValue:v}=e,{nTriggerFormChange:p,nTriggerFormInput:y}=ae;s&&ne(s,o,n),v&&ne(v,o,n),k&&ne(k,o,n),r.value=o,p(),y()}function pe(o){const{onBlur:n}=e,{nTriggerFormBlur:s}=ae;n&&ne(n,o),s()}function ue(){const{onClear:o}=e;o&&ne(o)}function me(o){const{onFocus:n,showOnFocus:s}=e,{nTriggerFormFocus:k}=ae;n&&ne(n,o),k(),s&&le()}function Fe(o){const{onSearch:n}=e;n&&ne(n,o)}function Te(o){const{onScroll:n}=e;n&&ne(n,o)}function Ce(){var s;const{remote:o,multiple:n}=e;if(o){const{value:k}=P;if(n){const{valueField:v}=e;(s=fe.value)==null||s.forEach(p=>{k.set(p[v],p)})}else{const v=ve.value;v&&k.set(v[e.valueField],v)}}}function he(o){const{onUpdateShow:n,"onUpdate:show":s}=e;n&&ne(n,o),s&&ne(s,o),X.value=o}function le(){ie.value||(he(!0),X.value=!0,e.filterable&&De())}function ee(){he(!1)}function ke(){$.value="",F.value=D}const se=I(!1);function xe(){e.filterable&&(se.value=!0)}function Ge(){e.filterable&&(se.value=!1,V.value||ke())}function qe(){ie.value||(V.value?e.filterable?De():ee():le())}function Me(o){var n,s;(s=(n=W.value)==null?void 0:n.selfRef)!=null&&s.contains(o.relatedTarget)||(R.value=!1,pe(o),ee())}function Oe(o){me(o),R.value=!0}function Ye(){R.value=!0}function Je(o){var n;(n=O.value)!=null&&n.$el.contains(o.relatedTarget)||(R.value=!1,pe(o),ee())}function Qe(){var o;(o=O.value)==null||o.focus(),ee()}function Ie(o){var n;V.value&&((n=O.value)!=null&&n.$el.contains(ft(o))||ee())}function Be(o){if(!Array.isArray(o))return[];if(Y.value)return Array.from(o);{const{remote:n}=e,{value:s}=q;if(n){const{value:k}=P;return o.filter(v=>s.has(v)||k.has(v))}else return o.filter(k=>s.has(k))}}function be(o){t(o.rawNode)}function t(o){if(ie.value)return;const{tag:n,remote:s,clearFilterAfterSelect:k,valueField:v}=e;if(n&&!s){const{value:p}=F,y=p[0]||null;if(y){const G=M.value;G.length?G.push(y):M.value=[y],F.value=D}}if(s&&P.value.set(o[v],o),e.multiple){const p=Be(T.value),y=p.findIndex(G=>G===o[v]);if(~y){if(p.splice(y,1),n&&!s){const G=i(o[v]);~G&&(M.value.splice(G,1),k&&($.value=""))}}else p.push(o[v]),k&&($.value="");oe(p,de(p))}else{if(n&&!s){const p=i(o[v]);~p?M.value=[M.value[p]]:M.value=D}_e(),ee(),oe(o[v],o)}}function i(o){return M.value.findIndex(n=>n[e.valueField]===o)}function J(o){V.value||le();const{value:n}=o.target;$.value=n;const{tag:s,remote:k}=e;if(Fe(n),s&&!k){if(!n){F.value=D;return}const{onCreate:v}=e,p=v?v(n):{[e.labelField]:n,[e.valueField]:n},{valueField:y,labelField:G}=e;L.value.some(ce=>ce[y]===p[y]||ce[G]===p[G])||M.value.some(ce=>ce[y]===p[y]||ce[G]===p[G])?F.value=D:F.value=[p]}}function Xe(o){o.stopPropagation();const{multiple:n,tag:s,remote:k,clearCreatedOptionsOnClear:v}=e;!n&&e.filterable&&ee(),s&&!k&&v&&(M.value=D),ue(),n?oe([],[]):oe(null,null)}function Ze(o){!no(o,"action")&&!no(o,"empty")&&!no(o,"header")&&o.preventDefault()}function eo(o){Te(o)}function $e(o){var n,s,k,v,p;if(!e.keyboard){o.preventDefault();return}switch(o.key){case" ":if(e.filterable)break;o.preventDefault();case"Enter":if(!((n=O.value)!=null&&n.isComposing)){if(V.value){const y=(s=W.value)==null?void 0:s.getPendingTmNode();y?be(y):e.filterable||(ee(),_e())}else if(le(),e.tag&&se.value){const y=F.value[0];if(y){const G=y[e.valueField],{value:ce}=T;e.multiple&&Array.isArray(ce)&&ce.includes(G)||t(y)}}}o.preventDefault();break;case"ArrowUp":if(o.preventDefault(),e.loading)return;V.value&&((k=W.value)==null||k.prev());break;case"ArrowDown":if(o.preventDefault(),e.loading)return;V.value?(v=W.value)==null||v.next():le();break;case"Escape":V.value&&(nt(o),ee()),(p=O.value)==null||p.focus()}}function _e(){var o;(o=O.value)==null||o.focus()}function De(){var o;(o=O.value)==null||o.focusInput()}function oo(){var o;V.value&&((o=u.value)==null||o.syncPosition())}Ce(),Ke(Se(e,"options"),Ce);const to={focus:()=>{var o;(o=O.value)==null||o.focus()},focusInput:()=>{var o;(o=O.value)==null||o.focusInput()},blur:()=>{var o;(o=O.value)==null||o.blur()},blurInput:()=>{var o;(o=O.value)==null||o.blurInput()}},Ee=K(()=>{const{self:{menuBoxShadow:o}}=w.value;return{"--n-menu-box-shadow":o}}),we=c?Ne("select",void 0,Ee,e):void 0;return{...to,mergedStatus:ge,mergedClsPrefix:g,mergedBordered:B,namespace:x,treeMate:_,isMounted:bt(),triggerRef:O,menuRef:W,pattern:$,uncontrolledShow:X,mergedShow:V,adjustedTo:co(e),uncontrolledValue:r,mergedValue:T,followerRef:u,localizedPlaceholder:N,selectedOption:ve,selectedOptions:fe,mergedSize:Pe,mergedDisabled:ie,focused:R,activeWithoutMenuOpen:se,inlineThemeDisabled:c,onTriggerInputFocus:xe,onTriggerInputBlur:Ge,handleTriggerOrMenuResize:oo,handleMenuFocus:Ye,handleMenuBlur:Je,handleMenuTabOut:Qe,handleTriggerClick:qe,handleToggle:be,handleDeleteOption:t,handlePatternInput:J,handleClear:Xe,handleTriggerBlur:Me,handleTriggerFocus:Oe,handleKeydown:$e,handleMenuAfterLeave:ke,handleMenuClickOutside:Ie,handleMenuScroll:eo,handleMenuKeydown:$e,handleMenuMousedown:Ze,mergedTheme:w,cssVars:c?void 0:Ee,themeClass:we==null?void 0:we.themeClass,onRender:we==null?void 0:we.onRender}},render(){return a(),h("div",{class:m(`${this.mergedClsPrefix}-select`)},[Co(ht,null,{_:1,default:ye(()=>[(a(),re(gt,null,{_:1,default:ye(()=>(a(),re(Qt,{ref:"triggerRef",inlineThemeDisabled:this.inlineThemeDisabled,status:this.mergedStatus,inputProps:this.inputProps,clsPrefix:this.mergedClsPrefix,showArrow:this.showArrow,maxTagCount:this.maxTagCount,ellipsisTagPopoverProps:this.ellipsisTagPopoverProps,bordered:this.mergedBordered,active:this.activeWithoutMenuOpen||this.mergedShow,pattern:this.pattern,placeholder:this.localizedPlaceholder,selectedOption:this.selectedOption,selectedOptions:this.selectedOptions,multiple:this.multiple,renderTag:this.renderTag,renderLabel:this.renderLabel,filterable:this.filterable,clearable:this.clearable,disabled:this.mergedDisabled,size:this.mergedSize,theme:this.mergedTheme.peers.InternalSelection,labelField:this.labelField,valueField:this.valueField,themeOverrides:this.mergedTheme.peerOverrides.InternalSelection,loading:this.loading,focused:this.focused,onClick:this.handleTriggerClick,onDeleteOption:this.handleDeleteOption,onPatternInput:this.handlePatternInput,onClear:this.handleClear,onBlur:this.handleTriggerBlur,onFocus:this.handleTriggerFocus,onKeydown:this.handleKeydown,onPatternBlur:this.onTriggerInputBlur,onPatternFocus:this.onTriggerInputFocus,onResize:this.handleTriggerOrMenuResize,ignoreComposition:this.ignoreComposition},{_:1,arrow:ye(()=>{var e,g;return[(g=(e=this.$slots).arrow)==null?void 0:g.call(e)]})},8,["inlineThemeDisabled","status","inputProps","clsPrefix","showArrow","maxTagCount","ellipsisTagPopoverProps","bordered","active","pattern","placeholder","selectedOption","selectedOptions","multiple","renderTag","renderLabel","filterable","clearable","disabled","size","theme","labelField","valueField","themeOverrides","loading","focused","onClick","onDeleteOption","onPatternInput","onClear","onBlur","onFocus","onKeydown","onPatternBlur","onPatternFocus","onResize","ignoreComposition"])))})),(a(),re(kt,{ref:"followerRef",show:this.mergedShow,to:this.adjustedTo,teleportDisabled:this.adjustedTo===co.tdkey,containerClass:this.namespace,width:this.consistentMenuWidth?"target":void 0,minWidth:"target",placement:this.placement},{_:1,default:ye(()=>(a(),re(pt,{name:"fade-in-scale-up-transition",appear:this.isMounted,onAfterLeave:this.handleMenuAfterLeave},{_:1,default:ye(()=>{var e,g,B;return this.mergedShow||this.displayDirective==="show"?((e=this.onRender)==null||e.call(this),mt((a(),re(St,Le(this.menuProps,{ref:"menuRef",onResize:this.handleTriggerOrMenuResize,inlineThemeDisabled:this.inlineThemeDisabled,virtualScroll:this.consistentMenuWidth&&this.virtualScroll,class:[`${this.mergedClsPrefix}-select-menu`,this.themeClass,(g=this.menuProps)==null?void 0:g.class],clsPrefix:this.mergedClsPrefix,focusable:!0,labelField:this.labelField,valueField:this.valueField,autoPending:!0,nodeProps:this.nodeProps,theme:this.mergedTheme.peers.InternalSelectMenu,themeOverrides:this.mergedTheme.peerOverrides.InternalSelectMenu,treeMate:this.treeMate,multiple:this.multiple,size:this.menuSize,renderOption:this.renderOption,renderLabel:this.renderLabel,value:this.mergedValue,style:[(B=this.menuProps)==null?void 0:B.style,this.cssVars],onToggle:this.handleToggle,onScroll:this.handleMenuScroll,onFocus:this.handleMenuFocus,onBlur:this.handleMenuBlur,onKeydown:this.handleMenuKeydown,onTabOut:this.handleMenuTabOut,onMousedown:this.handleMenuMousedown,show:this.mergedShow,showCheckmark:this.showCheckmark,resetMenuOnOptionsChange:this.resetMenuOnOptionsChange,scrollbarProps:this.scrollbarProps}),{_:1,empty:ye(()=>{var x,c;return[(c=(x=this.$slots).empty)==null?void 0:c.call(x)]}),header:ye(()=>{var x,c;return[(c=(x=this.$slots).header)==null?void 0:c.call(x)]}),action:ye(()=>{var x,c;return[(c=(x=this.$slots).action)==null?void 0:c.call(x)]})},16,["onResize","inlineThemeDisabled","virtualScroll","class","clsPrefix","labelField","valueField","nodeProps","theme","themeOverrides","treeMate","multiple","size","renderOption","renderLabel","value","style","onToggle","onScroll","onFocus","onBlur","onKeydown","onTabOut","onMousedown","show","showCheckmark","resetMenuOnOptionsChange","scrollbarProps"])),this.displayDirective==="show"?[[Ct,this.mergedShow],[vo,this.handleMenuClickOutside,void 0,{capture:!0}]]:[[vo,this.handleMenuClickOutside,void 0,{capture:!0}]])):null})},8,["appear","onAfterLeave"])))},8,["show","to","teleportDisabled","containerClass","width","placement"]))])})],2)}});export{an as C,sn as S};
