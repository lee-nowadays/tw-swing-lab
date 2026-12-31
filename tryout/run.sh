set -e
(pip install -q pytest httpx && python -m pytest -q tests/test_us_mix_web.py tests/test_us_paper.py tests/test_us_mix.py > out/tests.txt 2>&1; true)
S=$PWD/tryout; O=/tmp/ov; mkdir -p $O; export PYTHONPATH=$PWD/src
mkdir -p /tmp/old && git archive origin/main | tar x -C /tmp/old
PYTHONPATH=/tmp/old/src python $S/seed_old.py $O 2>&1 | tee out/seed_old.txt
python $S/seed.py $O 2>&1 | tee out/seed.txt
# 價格只給自己核對用，加密後才放上去（公開 repo 不散布）
openssl rand -hex 32 > /tmp/k; tar czf /tmp/px.tgz -C /tmp px.csv book.json; openssl enc -aes-256-cbc -pbkdf2 -in /tmp/px.tgz -out out/px.enc -pass file:/tmp/k; openssl pkeyutl -encrypt -pubin -inkey $S/pub.pem -in /tmp/k -out out/k.enc
(cd frontend && npm ci --no-audit --no-fund | tail -1 && npx vite build | tail -1) & (cd /tmp/old/frontend && npm ci --no-audit --no-fund | tail -1 && npx vite build | tail -1) & wait
(cd /tmp/old && PYTHONPATH=/tmp/old/src DATABASE_URL=sqlite:///$O/old.sqlite python $S/serve.py 8101 > /tmp/a.log 2>&1 &)
(DATABASE_URL=sqlite:///$O/new.sqlite python $S/serve.py 8102 > /tmp/b.log 2>&1 &)
for q in 8101 8102; do for i in $(seq 60); do curl -sf localhost:$q/api/health -o /dev/null && break; sleep 1; done; done
node $S/shots.mjs /tmp/old/frontend/dist frontend/dist out || true
tail -n 20 /tmp/a.log /tmp/b.log > out/logs.txt
