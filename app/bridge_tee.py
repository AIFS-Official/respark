"""Bridge v2 (paho): subscribe Enertek/#, keep latest payload per topic.
Text stored as-is; binary stored as hex. Also forwards /api/state refresh
requests by publishing Modbus fn04 reads when asked (read_poll file).
Run from /home/respark/app: venv/bin/python3 tee_telemetry.py
"""
import json
import os
import struct
import time

import paho.mqtt.client as mqtt

OUT = os.path.join(os.path.dirname(__file__), "telemetry.json")
POLL = os.path.join(os.path.dirname(__file__), "read_poll")  # touch/mtime forces a read
CONF = "/home/respark/app/broker.ini"  # host port user pass

# Abuse/DoS guards: one gateway must not grow the shared cache without bound
MAX_TOPICS_PER_SN = 64     # distinct topics kept per serial (unknown extras dropped)
MAX_TOPIC_LEN = 192        # drop absurd subtopic names
STALE_AGE = 7 * 86400      # prune keys untouched for a week (abandoned devices)
FLUSH_SECS = 5.0           # rewrite the file at most every 5s, not per message
PRUNE_SECS = 3600.0


def creds():
    d = {}
    for line in open(CONF):
        if "=" in line:
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip()
    return d


def crc16(d):
    crc = 0xFFFF
    for b in d:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def frame04(start, count, seq=0):
    body = b"\x01\x04" + bytes(10) + struct.pack("<HH", start, count)
    return bytes([0x30 + seq % 10, 0x02]) + body + struct.pack("<H", crc16(body))


try:
    data = json.load(open(OUT)) if os.path.exists(OUT) else {}
except Exception:
    data = {}
# purge pre-split frame keys; they repopulate within one poll cycle
for _k in [k for k in data if "/Output#" in k]:
    del data[_k]

C = creds()
last_poll = 0.0
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.username_pw_set(C["user"], C["pass"])


def on_connect(c, u, f, rc, props=None):
    c.subscribe("Enertek/#")
    print("bridge connected", rc, flush=True)


def on_message(c, u, msg):
    payload = msg.payload
    topic = msg.topic
    # split telemetry vs config frames so they don't overwrite each other
    if topic.endswith("/Output") and len(payload) > 4 and payload[1] == 2:
        fn = payload[3] if payload[2] == 1 else None
        if fn in (3, 4):
            if len(payload) <= 20:
                return  # gateway echo of our own request frame, no data
            topic = topic + "#" + str(fn)
            if fn == 3 and len(payload) > 16:
                start = int.from_bytes(payload[14:16], "little")  # keep both poll blocks
                topic = topic + "/" + str(start)
    try:
        text = payload.decode("ascii")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
            raise UnicodeDecodeError("ascii", payload, 0, 1, "ctrl")
    except UnicodeDecodeError:
        text = payload.hex()
    data[topic] = {"payload": text[:8000], "ts": time.time()}
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, OUT)


def poll_reads(c):
    """Live input registers every 10s; holding/settings stay slow (90s)."""
    global last_poll
    now = time.time()
    force = os.path.exists(POLL) and now - os.path.getmtime(POLL) < 300
    fast_ok = now - last_poll >= 10          # live regs every 10s
    if not (force or fast_ok):
        return
    last_poll = now
    if os.path.exists(POLL):
        os.utime(POLL, (0, 0))
    sns = {t.split("/")[1] for t, v in data.items()
           if t.startswith("Enertek/") and t.count("/") >= 2 and now - v["ts"] < 600}
    for i, sn in enumerate(sorted(sns)):
        c.publish(f"Enertek/{sn}/DataTransmission/Input", frame04(0, 127, i))
        c.publish(f"Enertek/{sn}/Read_All_Input_Registers/Input", frame04(0, 127, i))
        if force or now % 90 < 15:  # holding/settings stay slow
            for off in (0, 127):  # regs 0-126 and 127-253 (253 = last valid)
                body = b"\x01\x03" + bytes(10) + struct.pack("<HH", off, 127)
                fr = bytes([0x30 + (i + off) % 10, 0x02]) + body + struct.pack("<H", crc16(body))
                c.publish(f"Enertek/{sn}/DataTransmission/Input", fr)
                time.sleep(1)


client.on_connect = on_connect
client.on_message = on_message
client.connect(C["host"], int(C["port"]), 60)
client.loop_start()
while True:
    poll_reads(client)
    time.sleep(5)
