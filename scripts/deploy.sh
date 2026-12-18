#!/bin/bash
# ReSpark deploy: git commit -> VPS, with proof of alignment.
# Usage: ./scripts/deploy.sh   (from repo root; requires clean tree + pushed)
set -e
cd "$(dirname "$0")/.."

# 1) guard: only deploy committed, pushed code
if ! git diff --quiet HEAD 2>/dev/null; then
  echo "REFUSED: uncommitted changes in working tree — commit first"; exit 1
fi
BR=$(git rev-parse --abbrev-ref HEAD)
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/$BR 2>/dev/null)" ]; then
  echo "REFUSED: local HEAD not pushed to origin/$BR — push first"; exit 1
fi
SHA=$(git rev-parse --short HEAD)

# 2) ship exactly this commit (not the working dir!) + stamp version
echo "deploying commit $SHA ..."
git archive HEAD | ssh altare-sg2 "rm -rf /tmp/respark_new && mkdir -p /tmp/respark_new && tar -x -C /tmp/respark_new && echo $SHA > /tmp/respark_new/VERSION"

# 3) atomic-ish swap: overlay app code, never touch runtime data (db/venv/logs)
ssh altare-sg2 "bash -s" <<'REMOTE'
set -e
SRC=/tmp/respark_new/app
DST=/home/respark/app
[ -f "$SRC/main.py" ] || { echo "REFUSED: main.py missing in payload"; exit 1; }
cp "$SRC/main.py" "$DST/main.py.new"
python3 -c "import ast; ast.parse(open('$DST/main.py.new').read())" || { echo "REFUSED: syntax error"; rm -f "$DST/main.py.new"; exit 1; }
mv "$DST/main.py.new" "$DST/main.py"
[ -f "$SRC/sampler.py" ] && cp "$SRC/sampler.py" "$DST/sampler.py"
cp -r "$SRC/static/." "$DST/static/"
chown -R respark:respark "$DST/main.py" "$DST/static"
cp /tmp/respark_new/VERSION "$DST/VERSION"
chown respark:respark "$DST/VERSION"
rm -rf /tmp/respark_new
# restart app
P=$(ps -eo pid,cmd | grep "uvicorn mai[n]:app" | awk '{print $1}')
kill $P 2>/dev/null; sleep 1
bash /root/bootstrap.sh
sleep 4
CODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:3002/)
echo "site: $CODE"
curl -s http://127.0.0.1:3002/api/version; echo
REMOTE
echo "deployed $SHA"
