import { createRequire } from "node:module"; const require = createRequire("/tmp/pw/"); const { chromium } = require("playwright");
import fs from "node:fs"; import http from "node:http"; import path from "node:path";
const root=path.resolve("frontend/dist"), fw=JSON.parse(fs.readFileSync("tryout/forward.json")), paper=fs.readFileSync("tryout/paper.json"); let which="a";
const T={".html":"text/html",".js":"text/javascript",".css":"text/css",".svg":"image/svg+xml",".json":"application/json"};
http.createServer((q,r)=>{const u=q.url.split("?")[0]; const J=(b,c=200)=>{r.writeHead(c,{"content-type":"application/json"});r.end(b)};
 if(u==="/api/forward")return J(JSON.stringify(fw[which])); if(u==="/api/paper")return J(paper); if(u.startsWith("/api/"))return J("{}",404);
 let f=path.join(root,path.extname(u)?u:"index.html"); fs.readFile(f,(e,b)=>{r.writeHead(e?404:200,{"content-type":T[path.extname(f)]||"application/octet-stream"});r.end(b)})}).listen(8123);
const b=await chromium.launch({executablePath:'/usr/bin/google-chrome'}); fs.mkdirSync("/tmp/png",{recursive:true});
for(const w of [390,320]) for(which of ["a","b","c"]) for (const open of [false,true]) { if(open&&(w===320||which!=="a"))continue;
 const p=await b.newPage({viewport:{width:w,height:844},deviceScaleFactor:2}); p.on("pageerror",e=>console.log("ERR",e.message));
 await p.goto("http://127.0.0.1:8123/paper#forward"); await p.waitForTimeout(1500);
 await p.evaluate(()=>{for(const d of document.querySelectorAll("details"))if(d.querySelector("#forward"))d.open=true});
 if(open) await p.evaluate(()=>{for(const d of document.querySelectorAll("#forward details"))d.open=true});
 await p.waitForTimeout(500);
 const over=await p.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth);
 await p.addStyleTag({content:"nav.tabs,.topbar,header.bar{display:none!important} *{position:static!important}"}); const el=await p.$("#forward"); if(!el){console.log("no el",await p.evaluate(()=>document.body.innerText.slice(0,300)));await p.screenshot({path:`/tmp/png/x-${w}-${which}.png`});continue}
 await p.evaluate(()=>{const e=document.createElement("div");e.textContent="假資料，只是看畫面";e.style.cssText="background:#b45309;color:#fff;padding:6px 12px;font-size:14px;margin-bottom:8px;border-radius:6px";document.querySelector("#forward").prepend(e)});
 await el.screenshot({path:`/tmp/png/${which}-${w}${open?"-open":""}.png`}); console.log(which,w,open,"over",over); await p.close(); }
await b.close(); process.exit(0);
