"""Bridge: subscribe Enertek/# on local broker, keep latest payload per topic.
Output: /home/respark/app/telemetry.json  {topic: {payload, ts}}
Run: mosquitto_sub -h 127.0.0.1 -p 1883 -u respark_hub -P <pw> -v -t 'Enertek/#' | python3 tee_telemetry.py
"""
import json
import os
import sys
import time

OUT = os.path.join(os.path.dirname(__file__), "telemetry.json")

# abuse guards (same rationale as bridge_tee.py): a single gateway publishing
# arbitrary subtopics must not grow the shared cache without bound
MAX_TOPICS_PER_SN = 64
MAX_TOPIC_LEN = 192
STALE_AGE = 7 * 86400
FLUSH_SECS = 5.0
PRUNE_SECS = 3600.0

try:
    data = json.load(open(OUT)) if os.path.exists(OUT) else {}
except Exception:
    data = {}


def prune_stale():
    now = time.time()
    for k in [k for k, v in data.items()
              if not (isinstance(v, dict) and now - v.get("ts", 0) < STALE_AGE)]:
        del data[k]


def flush():
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, OUT)


def topic_ok(topic):
    if len(topic) > MAX_TOPIC_LEN or topic.count("/") < 2:
        return False
    if topic not in data:
        sn = topic.split("/")[1]
        n = sum(1 for k in data if len(k.split("/")) > 1 and k.split("/")[1] == sn)
        if n >= MAX_TOPICS_PER_SN:
            return False
    return True


prune_stale()
flush()
last_flush = 0.0
last_prune = time.time()
dirty = False

for line in sys.stdin:
    line = line.rstrip("\n")
    if " " not in line:
        topic, payload = line, ""
    else:
        topic, payload = line.split(" ", 1)
    if not topic_ok(topic):
        continue
    data[topic] = {"payload": payload[:4000], "ts": time.time()}
    dirty = True
    now = time.time()
    if dirty and now - last_flush >= FLUSH_SECS:
        flush()
        dirty = False
        last_flush = now
    if now - last_prune >= PRUNE_SECS:
        prune_stale()
        last_prune = now
