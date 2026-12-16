"""Bridge: subscribe Enertek/# on local broker, keep latest payload per topic.
Output: /home/respark/app/telemetry.json  {topic: {payload, ts}}
Run: mosquitto_sub -h 127.0.0.1 -p 1883 -u respark_hub -P <pw> -v -t 'Enertek/#' | python3 tee_telemetry.py
"""
import json
import os
import sys
import time

OUT = os.path.join(os.path.dirname(__file__), "telemetry.json")

try:
    data = json.load(open(OUT)) if os.path.exists(OUT) else {}
except Exception:
    data = {}

for line in sys.stdin:
    line = line.rstrip("\n")
    if " " not in line:
        topic, payload = line, ""
    else:
        topic, payload = line.split(" ", 1)
    data[topic] = {"payload": payload[:4000], "ts": time.time()}
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, OUT)
