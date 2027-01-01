#!/usr/bin/env python3
"""One-shot holding-register readback: mqtt_readback.py <sn> <reg>
Subscribes DataTransmission/Output, publishes fn03(reg,1), prints the value."""
import struct
import sys
import time

import paho.mqtt.client as mqtt

import mqtt_tls  # sibling file in the deploy dir (/home/respark/app)

C = {}
for line in open("/home/respark/app/broker.ini"):
    if "=" in line:
        k, v = line.split("=", 1)
        C[k.strip()] = v.strip()

sn, reg = sys.argv[1], int(sys.argv[2])
count = int(sys.argv[3]) if len(sys.argv) > 3 else 1
got = {}


def crc16(d):
    crc = 0xFFFF
    for b in d:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def on_msg(c, u, m):
    p = m.payload
    if len(p) > 18 and p[0] in range(0x30, 0x3A) and p[1] == 2 and p[2] == 1 and p[3] == 3:
        b = p[2:]
        nb = b[14]
        if len(b) == 15 + nb + 2 and crc16(b[:-2]) == int.from_bytes(b[-2:], "little"):
            if int.from_bytes(b[12:14], "little") == reg and nb == count * 2:
                got["v"] = ",".join(str(struct.unpack("<H", b[15 + i * 2:17 + i * 2])[0]) for i in range(count))


body = b"\x01\x03" + bytes(10) + struct.pack("<HH", reg, count)
req = bytes([0x31, 0x02]) + body + struct.pack("<H", crc16(body))

c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.username_pw_set(C["user"], C["pass"])
# X-808cbef466: optional broker TLS — no-op unless broker.ini has tls=1
# (or RESPARK_MQTT_TLS=1); default stays today's plain TCP.
mqtt_tls.apply_paho_tls(c, C)
c.on_message = on_msg
c.connect(C["host"], int(C["port"]), 30)
c.subscribe("Enertek/%s/DataTransmission/Output" % sn)
c.loop_start()
time.sleep(0.5)
c.publish("Enertek/%s/DataTransmission/Input" % sn, req)
deadline = time.time() + 15
while time.time() < deadline and "v" not in got:
    time.sleep(0.3)
c.loop_stop()
print(got.get("v", "TIMEOUT"))
