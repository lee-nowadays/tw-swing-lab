set -e
S=$PWD/try; O=/tmp/ovdb; export PYTHONPATH=$PWD/src
python $S/seed.py $O 2>&1 | grep -v "^模擬帳戶"
rm -rf /tmp/new /tmp/old && cp -r frontend /tmp/new && mkdir /tmp/old && git archive origin/main | tar x -C /tmp/old
(cd /tmp/new && npm ci --no-audit --no-fund | tail -1 && npx vite build | tail -1) & (cd /tmp/old/frontend && npm ci --no-audit --no-fund | tail -1 && npx vite build | tail -1) & wait
p=8101; J="{"
add() { # 名字 資料庫 程式 額外
  cp $O/$2.sqlite /tmp/run-$1.sqlite
  (cd $3 && env PYTHONPATH=$3/src DATABASE_URL=sqlite:////tmp/run-$1.sqlite $4 python $S/serve.py $p > /tmp/run-$1.log 2>&1 &)
  J="$J\"$1\":{\"back\":$p,\"old\":$5},"; p=$((p+1)); }
add before d60 /tmp/old A=1 true
for n in wait0 wait vwait d3 d60 late passed np; do add $n $n $PWD A=1 false; done
add err500 d60 $PWD BREAK=1 false
echo "${J%,}}" > /tmp/ports.json; cat /tmp/ports.json
for q in $(seq 8101 $((p-1))); do for i in $(seq 60); do curl -sf localhost:$q/api/paper -o /dev/null && break; sleep 1; done; done
curl -s -o /dev/null -w "壞掉的那支 %{http_code}\n" localhost:$((p-1))/api/overnight-vote
PORTS=/tmp/ports.json node $S/shots.mjs /tmp/old/frontend/dist /tmp/new/dist $PWD/out
cp $O/*.json out/; tail -n 3 /tmp/run-*.log | grep -v "^$" | tail -60
