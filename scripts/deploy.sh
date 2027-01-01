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

# 2) ship exactly this commit (not the working dir!) + stamp version.
#    Stage in a root-only, unpredictable dir (mktemp -d under umask 077): a
#    fixed path in world-writable /tmp let another local VPS user swap the
#    payload between the extract session and the install session.
echo "deploying commit $SHA ..."
STAGE=$(ssh altare-sg2 'umask 077 && mktemp -d')
[ -n "$STAGE" ] || { echo "REFUSED: could not stage on VPS"; exit 1; }
git archive HEAD | ssh altare-sg2 "tar -x -C '$STAGE' && echo '$SHA' > '$STAGE/VERSION'"

# 3) atomic-ish swap: overlay app code, never touch runtime data (db/venv/logs)
ssh altare-sg2 "STAGE='$STAGE' bash -s" <<'REMOTE'
set -e
SRC=$STAGE/app
DST=/home/respark/app
[ -f "$SRC/main.py" ] || { echo "REFUSED: main.py missing in payload"; exit 1; }
cp "$SRC/main.py" "$DST/main.py.new"
python3 -c "import ast; ast.parse(open('$DST/main.py.new').read())" || { echo "REFUSED: syntax error"; rm -f "$DST/main.py.new"; exit 1; }
mv "$DST/main.py.new" "$DST/main.py"
# mqtt_tls.py must land with main.py — main.py imports it at startup (X-808cbef466)
cp "$SRC/mqtt_tls.py" "$DST/mqtt_tls.py"
python3 -c "import ast; ast.parse(open('$DST/mqtt_tls.py').read())" || { echo "REFUSED: syntax error in mqtt_tls.py"; exit 1; }
[ -f "$SRC/sampler.py" ] && cp "$SRC/sampler.py" "$DST/sampler.py"
cp -r "$SRC/static/." "$DST/static/"
chown -R respark:respark "$DST/main.py" "$DST/mqtt_tls.py" "$DST/static"
cp "$STAGE/VERSION" "$DST/VERSION"
chown respark:respark "$DST/VERSION"
rm -rf "$STAGE"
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
