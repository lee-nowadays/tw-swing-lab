set -e
# 用真的前端程式做一份能點的預覽：網址改成 #、不註冊離線、/api 換成檔案
rm -rf /tmp/pv && cp -r frontend /tmp/pv && cd /tmp/pv
sed -i 's/createWebHistory/createWebHashHistory/g; s/^setupPwa();//' src/main.js
sed -i 's#<link rel="manifest"[^>]*>##; s#<link rel="apple-touch-icon"[^>]*>##; s#<title>.*</title>#<title>台股美股切換預覽</title><meta name="claude:search" content="買點網站的預覽版：最上面可以切換台股和美股，有市場、選股、個股、持倉。持倉和台股數字是假的，美股是抓好的收盤資料。">#; s#<div id="app">#<p style="margin:0;padding:6px 16px;font:13px/1.5 sans-serif;background:\#5b4300;color:\#fff;text-align:center">預覽版：持倉和台股數字都是假的；美股是 12/24 收盤，不會更新</p><div id="app">#; s#<script type="module"#<script src="./shim.js"></script><script type="module"#' index.html
rm -rf public; mkdir public
npx vite build --base=./ 2>&1 | tail -5
cp "$OLDPWD/tryout/shim.js" dist/ && cp -r "$OLDPWD/out/data" dist/data
rm -rf "$OLDPWD/out/site" && cp -r dist "$OLDPWD/out/site"
