#!/bin/bash
# Deploy ReSpark v0 to altare-sg2:/home/respark/app (overlay; keeps venv + .env)
set -e
cd "$(dirname "$0")"
rsync -az app/main.py altare-sg2:/home/respark/app/main.py
rsync -az app/mqtt_tls.py altare-sg2:/home/respark/app/mqtt_tls.py  # main.py imports it (X-808cbef466)
rsync -az app/static altare-sg2:/home/respark/app/static
ssh altare-sg2 'PID=$(ss -ltnp | grep :3002 | grep -oE "pid=[0-9]+" | head -1 | cut -d= -f2); [ -n "$PID" ] && kill $PID; sleep 2; bash /root/bootstrap.sh >/tmp/bs.log 2>&1; sleep 5; ss -tln | grep -q :3002 && echo SVC_UP; curl -s -m 8 -o /dev/null -w "local:%{http_code}\n" http://127.0.0.1:3002/'
curl -s -m 12 -A "Mozilla/5.0" -o /dev/null -w "public:%{http_code}\n" https://respark.cc/
