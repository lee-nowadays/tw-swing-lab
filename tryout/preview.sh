set -e
R=$PWD; rm -rf /tmp/pv && cp -r frontend /tmp/pv && cd /tmp/pv
sed -i 's/createWebHistory/createWebHashHistory/g; s/^setupPwa();//' src/main.js
sed -i 's#<link rel="manifest"[^>]*>##; s#<link rel="apple-touch-icon"[^>]*>##; s#<title>.*</title>#<title>資產頁預覽</title><meta name="claude:search" content="買點網站「資產」頁的預覽版：台股、美股、現金、信貸、曝險和風險線，數字都是假的。">#; s#<div id="app">#<p style="margin:0;padding:6px 16px;font:13px/1.5 sans-serif;background:\#5b4300;color:\#fff;text-align:center">預覽版，數字全是假的。可以試填，關掉就沒了，先不要填真的金額</p><div id="app">#; s#<script type="module"#<script src="./data.js"></script><script src="./shim.js"></script><script type="module"#' index.html
python3 - <<'PY'
import re
s=open('vite.config.js').read()
s=re.sub(r'manualChunks\(id\) \{.*?\n        \},','inlineDynamicImports: true,',s,flags=re.S)
open('vite.config.js','w').write(s)
PY
rm -rf public; mkdir public
npx vite build --base=./ 2>&1 | tail -4
cp $R/tryout/shim.js dist/; (printf 'window.__DATA__='; cat $R/out/base.json) > dist/data.js
rm -rf $R/out/site; cp -r dist $R/out/site
