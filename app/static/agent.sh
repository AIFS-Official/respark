#!/bin/sh
# ReSpark gateway setup — installs the ReSpark agent (task puller) on the gateway.
# Get your personal command at https://respark.cc/start
# Manual use: sh agent.sh <SN> <TOKEN>
SN="__SN__"
TKV="__TK__"
API="https://respark.cc"
[ -n "$1" ] && SN="$1"
[ -n "$2" ] && TKV="$2"
[ "$TKV" = "__T""K__" ] && TKV=""
if [ -z "$SN" ] || [ -z "$TKV" ]; then
  echo "ERROR: missing setup code. Copy the full command again from https://respark.cc/start"
  exit 1
fi

mkdir -p /etc/respark
chmod 700 /etc/respark   # root-only: holds the device token and the fetched task file

cat > /usr/sbin/respark-agent <<'AGENT_EOF'
#!/bin/sh
# ReSpark agent — gateway-side task puller (cron: * * * * * /usr/sbin/respark-agent)
# Requires: /etc/respark/agent.conf with API= SN= TOKEN=
C=/etc/respark/agent.conf
[ -f "$C" ] || exit 0
. "$C"
[ -n "$API" ] && [ -n "$SN" ] && [ -n "$TOKEN" ] || exit 0

umask 077
T=/etc/respark/task.sh   # root-only dir: /tmp lets a local writer symlink/plant the executed file
# token travels in a header, not the query (queries land in server access logs)
HDR="X-Respark-Token: $TOKEN"
URL="$API/agent/task?sn=$SN"

if command -v curl >/dev/null 2>&1; then
  CODE=$(curl -m 15 -s -H "$HDR" "$URL" -o "$T" -w "%{http_code}" 2>/dev/null)
  [ "$CODE" = "200" ] || exit 0
else
  rm -f "$T"
  wget -q -T 15 -O "$T" --header "$HDR" "$URL" 2>/dev/null || exit 0
fi
[ -s "$T" ] || exit 0

OUT=$(sh "$T" 2>&1 | head -c 1500)
if command -v curl >/dev/null 2>&1; then
  curl -m 15 -s -X POST -H "$HDR" -H 'Content-Type: text/plain' --data-binary "$OUT" "$API/agent/ack?sn=$SN" >/dev/null 2>&1
else
  printf '%s' "$OUT" > /etc/respark/ack.txt
  wget -q -T 15 -O /dev/null \
    --header "$HDR" \
    --header 'Content-Type: text/plain' \
    --post-file /etc/respark/ack.txt \
    "$API/agent/ack?sn=$SN" 2>/dev/null
  rm -f /etc/respark/ack.txt
fi
rm -f "$T"
exit 0
AGENT_EOF
chmod 755 /usr/sbin/respark-agent

umask 077
cat > /etc/respark/agent.conf <<EOF
API=$API
SN=$SN
TOKEN=${TKV}
EOF

CRON_FILE=/etc/crontabs/root
touch "$CRON_FILE"
if ! grep -qF "respark-agent" "$CRON_FILE"; then
  echo "* * * * * /usr/sbin/respark-agent" >> "$CRON_FILE"
  /etc/init.d/cron restart 2>/dev/null || true
fi

/usr/sbin/respark-agent >/dev/null 2>&1 &

# Point the gateway at the ReSpark broker right now (route markers only; the
# vendor daemon and its MQTT stack are untouched). Reboot applies both lines.
grep -q in.tm.enertek /etc/hosts || echo "__BIP__ in.tm.enertek.com.au # respark" >> /etc/hosts
grep -q 'DNAT.*__BIP__:__BPORT__' /etc/firewall.user || echo 'iptables -t nat -A OUTPUT -p tcp --dport 1884 -j DNAT --to-destination __BIP__:__BPORT__' >> /etc/firewall.user

# Tell the server the cloud switch is done (agent reports independently later);
# token in a header so it stays out of access logs
curl -m 15 -s -H "X-Respark-Token: $TKV" "https://respark.cc/api/setup-done?sn=$SN" >/dev/null 2>&1 \
  || wget -q -T 15 -O /dev/null --header "X-Respark-Token: $TKV" "https://respark.cc/api/setup-done?sn=$SN" 2>/dev/null

( sleep 25; reboot ) >/dev/null 2>&1 &

echo ""
echo "✅ Setup complete. The gateway restarts once (about a minute) and"
echo "   switches to the ReSpark cloud by itself. Log in at"
echo "   https://respark.cc — your battery will come online."
