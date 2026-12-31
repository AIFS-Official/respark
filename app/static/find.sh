#!/bin/bash
# ReSpark gateway finder — run on a laptop on your home Wi-Fi.
SN="__SN__"
TK="__TK__"
API="https://respark.cc"
[ -n "$1" ] && SN="$1"
[ -n "$2" ] && TK="$2"

GW=$(route -n get default 2>/dev/null | awk '/gateway/{print $3; exit}')
[ -z "$GW" ] && GW=$(ip route 2>/dev/null | awk '/default/{print $3; exit}')
PREFIX=""
case "$GW" in
  10.9.8.*) PREFIX="10.9.8" ;;
  [0-9]*.[0-9]*.[0-9]*) PREFIX=$(echo "$GW" | cut -d. -f1-3) ;;
esac

SUBNETS=""
for p in "$PREFIX" 10.9.8; do
  [ -n "$p" ] || continue
  case " $SUBNETS " in *" $p "*) ;; *) SUBNETS="$SUBNETS $p" ;; esac
done

TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
FOUND=""
for pfx in $SUBNETS; do
  echo "Searching network $pfx.0/24 for the gateway (usually under a minute)..."
  i=1
  while [ $i -le 254 ]; do
    j=0
    while [ $j -lt 40 ] && [ $((i + j)) -le 254 ]; do
      ip="$pfx.$((i + j))"
      ( curl -m 1 -s -o /dev/null "telnet://$ip:34522" 2>/dev/null && echo "$ip" >>"$TMP" ) &
      j=$((j + 1))
    done
    wait
    [ -s "$TMP" ] && break
    i=$((i + 40))
  done
  FOUND=$(head -n1 "$TMP")
  [ -n "$FOUND" ] && break
done

if [ -n "$FOUND" ]; then
  echo ""
  echo "  GATEWAY FOUND — $FOUND"
  curl -m 10 -s -o /dev/null -X POST -H "X-Respark-Token: $TK" "$API/api/gwip?sn=$SN&ip=$FOUND" 2>/dev/null
  echo "  Reported to respark.cc — step 3 on the setup page now has your IP ready."
  echo ""
  echo "  Next: open https://respark.cc/start and copy the step 3 command."
  exit 0
fi

echo ""
echo "  Gateway not found. Checklist:"
echo "   1. The gateway has power and is connected to your home internet (cable or Wi-Fi)."
echo "   2. This computer is on your home Wi-Fi — not a guest network or phone hotspot."
echo "   3. If your router isolates devices (IoT VLAN / AP isolation), join the Wi-Fi the"
echo "      gateway itself broadcasts (its name and password are the serial number on the"
echo "      label) and run this command again."
echo "   Still stuck? Take a screenshot and message us — a human will answer."
exit 1
