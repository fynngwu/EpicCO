#!/usr/bin/env python3
"""Unattended watchdog for the LKH islands.

- enforces the wall-clock deadline;
- alerts when the pool heartbeat stalls, the model channel goes quiet, no
  ledger event appears, the disk fills, or the GPU gets too hot;
- asks the drivers to restart (RESTART file) after a long stall, throttled;
- stops everything safely on a severe hardware condition.

It never touches the evaluation protocol: RESTART/STOP are the same files the
framework already uses for recovery.
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POOL = ROOT / os.environ.get("SE_POOL_DIR", "pool_lkh")
ISLANDS = [x for x in os.environ.get("SE_ISLANDS", "lkh_G3,lkh_S5,lkh_S6").split(",") if x]
PREFIX = os.environ.get("SE_LOG_PREFIX", "lkh")
LOG = ROOT / "logs" / ("%s_watchdog.log" % PREFIX)
HEALTH = ROOT / "logs" / ("%s_health.json" % PREFIX)
STATE = ROOT / "logs" / ("%s_watchdog_state.json" % PREFIX)


def log(msg):
    line = "%s %s" % (time.strftime("%F %T"), msg)
    with open(LOG, "a") as f:
        f.write(line + "\n")
    print(line, flush=True)


def touch(path, text=""):
    try:
        Path(path).write_text(text)
    except OSError:
        pass


def load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {"last_restart": 0, "last_model_alert": 0, "hot": 0}


def save_state(s):
    touch(STATE, json.dumps(s))


def gpu_temp():
    try:
        q = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout.strip()
        return float(q.splitlines()[0])
    except Exception:
        return None


def main():
    deadline = None
    try:
        deadline = float((ROOT / "logs" / ("%s_deadline" % PREFIX)).read_text().strip())
    except Exception:
        pass
    st = load_state()
    last_model = None
    last_model_t = time.time()
    last_ledger = {}
    stall_restarts = st.get("stall_restarts", 0)
    while True:
        now = time.time()
        if deadline and now >= deadline:
            log("deadline reached: stopping the campaigns")
            for name in ISLANDS:
                touch(ROOT / "camp" / name / "STOP", "deadline\n")
            touch(POOL / "STOP")
            return

        # pool heartbeat (a missing heartbeat at startup is not a stall)
        hb = POOL / "pool.hb"
        age = now - hb.stat().st_mtime if hb.exists() else None
        if age is not None and age > 180:
            log("ALERT pool heartbeat is %.0fs old" % age)

        # health snapshot
        try:
            H = json.loads(HEALTH.read_text())
        except Exception:
            H = {}
        # model activity
        req = (H.get("tokens") or {}).get("requests")
        if req is not None:
            if last_model is None:
                last_model, last_model_t = req, now
            elif req != last_model:
                last_model, last_model_t = req, now
            quiet = now - last_model_t
            if quiet > 2700 and now - st.get("last_model_alert", 0) > 1800:
                log("ALERT no model request for %.0f min (requests=%s)" % (quiet / 60.0, req))
                st["last_model_alert"] = now
                save_state(st)
            if quiet > 5400 and now - st.get("last_restart", 0) > 2700:
                log("model channel quiet for %.0f min: requesting a driver restart" % (quiet / 60.0))
                for name in ISLANDS:
                    touch(ROOT / "camp" / name / "RESTART")
                st["last_restart"] = now
                save_state(st)
        # ledger progress
        ages = []
        for name in ISLANDS:
            L = ROOT / "camp" / name / "priv" / "ledger.jsonl"
            try:
                ages.append(now - L.stat().st_mtime)
            except OSError:
                pass
        if ages and min(ages) > 3600 and now - st.get("last_restart", 0) > 2700:
            log("ALERT no ledger event for %.0f min on any island; requesting a restart" % (min(ages) / 60.0))
            for name in ISLANDS:
                touch(ROOT / "camp" / name / "RESTART")
            st["last_restart"] = now
            save_state(st)

        # disk
        try:
            free_gb = shutil.disk_usage(str(ROOT)).free / 1e9
            if free_gb < 5:
                log("ALERT only %.1f GB free" % free_gb)
        except OSError:
            pass

        # thermal
        t = gpu_temp()
        if t is not None:
            if t >= 93:
                st["hot"] = st.get("hot", 0) + 1
            else:
                st["hot"] = 0
            if t >= 97 and st["hot"] >= 3:
                log("SEVERE GPU temperature %.0fC three samples in a row: safe stop" % t)
                for name in ISLANDS:
                    touch(ROOT / "camp" / name / "STOP", "gpu temperature\n")
                touch(POOL / "STOP")
                save_state(st)
                return
            save_state(st)
        time.sleep(60)


if __name__ == "__main__":
    main()
