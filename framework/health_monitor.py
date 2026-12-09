#!/usr/bin/env python3
"""Append one health/usage sample per interval: CPU, GPU, pool, tokens, campaigns.

Reads only local files and the cc-switch request log; it never contacts the
model API.  Used by the supervisor and by status_lkh.sh.
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POOL = ROOT / os.environ.get("SE_POOL_DIR", "pool_lkh")
ISLANDS = [x for x in os.environ.get("SE_ISLANDS", "lkh_G3,lkh_S5,lkh_S6").split(",") if x]
PREFIX = os.environ.get("SE_LOG_PREFIX", "lkh")
CC_DB = Path(os.path.expanduser("~/.cc-switch/cc-switch.db"))


def cpu_temp():
    vals = []
    for p in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            vals.append(int(p.read_text().strip()) / 1000.0)
        except Exception:
            pass
    return max(vals) if vals else None


def gpu():
    try:
        q = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,memory.used,power.draw,"
             "clocks_throttle_reasons.active,clocks.sm", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
        if not q:
            return {}
        f = [x.strip() for x in q[0].split(",")]
        return {"temp": float(f[0]), "util": float(f[1]), "mem_mb": float(f[2]),
                "power_w": float(f[3]), "throttle": f[4], "sm_mhz": float(f[5])}
    except Exception:
        return {}


def pool_counts():
    def n(sub):
        try:
            return len(list((POOL / sub).glob("*.json")))
        except OSError:
            return 0
    return {"queue": n("queue"), "running": n("running"), "done": n("done")}


def tokens(t0):
    out = {"requests": 0, "input": 0, "output": 0, "cache_read": 0, "cost_usd": 0.0}
    try:
        c = sqlite3.connect("file:%s?mode=ro" % CC_DB, uri=True, timeout=5)
        row = c.execute(
            "select count(*), coalesce(sum(input_tokens),0), coalesce(sum(output_tokens),0), "
            "coalesce(sum(cache_read_tokens),0), coalesce(sum(total_cost_usd),0) "
            "from proxy_request_logs where created_at >= ?", (int(t0),)).fetchone()
        out.update(dict(zip(["requests", "input", "output", "cache_read", "cost_usd"], row)))
    except Exception:
        pass
    return out


def campaigns():
    out = {}
    for name in ISLANDS:
        C = ROOT / "camp" / name
        st = {}
        try:
            st = json.loads((C / "priv" / "state.json").read_text())
        except Exception:
            pass
        ledger = C / "priv" / "ledger.jsonl"
        try:
            n = sum(1 for _ in open(ledger))
            last = ledger.stat().st_mtime
        except Exception:
            n, last = 0, 0
        out[name] = {"version": st.get("version"), "evals": st.get("evals"),
                     "used_s": round(float(st.get("used", 0))), "ledger": n,
                     "last_event_age_s": round(time.time() - last) if last else None,
                     "done": (C / "DONE").exists()}
    return out


def main():
    start = None
    sf = ROOT / "logs" / ("%s_start" % PREFIX)
    try:
        start = float(sf.read_text().strip())
    except Exception:
        start = time.time()
    out_json = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "logs" / ("%s_health.json" % PREFIX)
    interval = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    csv_path = ROOT / "logs" / ("%s_health.csv" % PREFIX)
    new = not csv_path.exists()
    csv = open(csv_path, "a", buffering=1)
    if new:
        tags = [n.split("_")[-1] for n in ISLANDS]
        head = ("time,epoch,load1,cpu_temp_c,gpu_temp_c,gpu_util,gpu_mem_mb,gpu_power_w,sm_mhz,throttle,"
                "queue,running,done,requests,input_tokens,output_tokens,cache_read_tokens,cost_usd")
        head += "".join(",%s_v,%s_evals,%s_used_s,%s_last_age" % ((t,) * 4) for t in tags)
        csv.write(head + "\n")
    while True:
        t = time.time()
        g = gpu()
        p = pool_counts()
        tok = tokens(start)
        c = campaigns()
        try:
            load1 = os.getloadavg()[0]
        except OSError:
            load1 = -1
        ctemp = cpu_temp()
        row = [time.strftime("%F %T", time.localtime(t)), int(t), round(load1, 2), ctemp,
               g.get("temp"), g.get("util"), g.get("mem_mb"), g.get("power_w"), g.get("sm_mhz"),
               g.get("throttle"), p["queue"], p["running"], p["done"],
               tok["requests"], tok["input"], tok["output"], tok["cache_read"], round(tok["cost_usd"], 4)]
        for name in ISLANDS:
            x = c[name]
            row += [x["version"], x["evals"], x["used_s"], x["last_event_age_s"]]
        csv.write(",".join("" if v is None else str(v) for v in row) + "\n")
        snap = {"time": time.strftime("%F %T"), "epoch": int(t), "deadline": None,
                "start": int(start), "load1": load1, "cpu_temp_c": ctemp, "gpu": g,
                "pool": p, "tokens": tok, "campaigns": c}
        try:
            dl = float((ROOT / "logs" / ("%s_deadline" % PREFIX)).read_text().strip())
            snap["deadline"] = int(dl)
            snap["remaining_s"] = int(dl - t)
        except Exception:
            pass
        tmp = Path(str(out_json) + ".tmp")
        tmp.write_text(json.dumps(snap, indent=1))
        tmp.replace(out_json)
        time.sleep(interval)


if __name__ == "__main__":
    main()
