#!/usr/bin/env python3
"""10-min history sampler — run from root crontab:
*/10 * * * * cd /home/respark/app && venv/bin/python3 sampler.py >>/var/tmp/sampler.log 2>&1
Decodes latest telemetry frames, stores cumulative kWh counters per device.
"""
import json
import sqlite3
import time
from pathlib import Path

HERE = Path(__file__).parent
import sys
sys.path.insert(0, str(HERE))
from main import decode_frames, db  # reuse decoder + db conn

KEEP = 45 * 86400  # prune older than 45 days


def main():
    raw = json.loads((HERE / "telemetry.json").read_text())
    per_sn = {}
    for topic, val in raw.items():
        parts = topic.split("/")
        if len(parts) < 2 or parts[0] != "Enertek" or not isinstance(val, str):
            continue
        sn = parts[1]
        regs = decode_frames(val)
        if regs:
            per_sn.setdefault(sn, {}).update(regs)
    ts = int(time.time()) // 600 * 600
    n = 0
    with db() as c:
        owned = {r["sn"] for r in c.execute("SELECT sn FROM devices")}
        for sn, regs in per_sn.items():
            if sn not in owned:
                continue
            def g(reg, scale=0.01):
                v = regs.get(reg)
                return None if v is None else round(v * scale, 3)
            pv, exp, imp = g(28), g(36), g(37)
            if pv is None and exp is None and imp is None:
                continue
            c.execute(
                "INSERT OR REPLACE INTO history(sn,ts,pv,exp,imp,soc) VALUES(?,?,?,?,?,?)",
                (sn, ts, pv, exp, imp, regs.get(5)))
            n += 1
        c.execute("DELETE FROM history WHERE ts < ?", (int(time.time()) - KEEP,))
    print(f"{int(time.time())} sampled {n} device(s) into bucket {ts}")


if __name__ == "__main__":
    main()
