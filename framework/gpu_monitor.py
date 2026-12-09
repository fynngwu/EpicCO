#!/usr/bin/env python3
"""GPU/campaign monitor for the TSP islands.

  python3 framework/gpu_monitor.py <pool dir> <camp> [<camp> ...]

Every few seconds: one nvidia-smi sample into logs/gpu.csv, the pool heartbeat, and for each
campaign its committed version, evaluations, last ledger event, last failure and token use.
Writes logs/tsp_status.json and logs/tsp_status.txt.  Read-only towards the campaigns.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "logs"


def sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def gpu_sample():
    q = "index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw"
    out = sh(["nvidia-smi", "--query-gpu=" + q, "--format=csv,noheader,nounits"])
    rows = []
    for line in out.splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) >= 6:
            rows.append({"gpu": p[0], "name": p[1], "util": p[2], "mem_used": p[3], "mem_total": p[4],
                         "temp": p[5], "power": p[6] if len(p) > 6 else ""})
    return rows


def pool_state(pool):
    st = {}
    for name in ("pool.info", "pool.hb"):
        try:
            st[name] = json.loads((pool / name).read_text())
        except Exception:
            st[name] = None
    for sub in ("queue", "running"):
        try:
            st[sub] = len(list((pool / sub).glob("*.json")))
        except Exception:
            st[sub] = 0
    try:
        st["done"] = len(list((pool / "done").glob("*.json")))
    except Exception:
        st["done"] = 0
    return st


def tail_line(path, n=1):
    try:
        lines = path.read_text(errors="replace").strip().splitlines()
        return " | ".join(lines[-n:])[-300:]
    except Exception:
        return ""


def camp_state(c):
    out = {"name": c.name}
    try:
        st = json.loads((c / "priv" / "state.json").read_text())
        out.update(version=st.get("version"), evals=st.get("evals"), last_eval=st.get("last_eval"))
    except Exception:
        pass
    try:
        ref = json.loads((c / "priv" / "train_ref.json").read_text())
        vals = [v for v in ref.values() if v is not None]
        out["ref_min"] = min(vals) if vals else None
        out["ref_filled"] = len(vals)
    except Exception:
        pass
    last, last_ok, fails = None, None, 0
    try:
        lines = (c / "priv" / "ledger.jsonl").read_text(errors="replace").strip().splitlines()
        for line in lines[-400:]:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("ok") is False or r.get("kind") in ("refuse", "fail"):
                fails += 1
            if r.get("ok") is not False:
                last_ok = r
        if lines:
            last = json.loads(lines[-1])
    except Exception:
        pass
    out["last"] = last
    out["last_ok"] = last_ok
    out["recent_failures"] = fails
    try:
        p = c / "NOTES.md"
        out["notes_mtime"] = time.strftime("%F %T", time.localtime(p.stat().st_mtime)) if p.exists() else None
    except Exception:
        pass
    out["drive_tail"] = tail_line(c / "logs" / "drive.out")
    return out


def load_claims():
    out = {}
    try:
        for line in (ROOT / "islands" / "tsp_i3.jsonl").read_text(errors="replace").splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("camp"):
                out[r["camp"]] = r.get("text", "")
    except Exception:
        pass
    return out


def main():
    if len(sys.argv) < 3:
        print("usage: gpu_monitor.py <pool> <camp> [...]", file=sys.stderr)
        return 2
    pool = Path(sys.argv[1])
    camps = [ROOT / "camp" / c for c in sys.argv[2:]]
    claims = load_claims()
    LOG.mkdir(exist_ok=True)
    csv = LOG / "gpu.csv"
    if not csv.exists():
        csv.write_text("time,gpu,name,util_pct,mem_used_mib,mem_total_mib,temp_c,power_w\n")
    last_tokens = 0.0
    tokens = {}
    while True:
        now = time.time()
        ts = time.strftime("%F %T")
        gpus = gpu_sample()
        with open(csv, "a") as f:
            for g in gpus:
                f.write("%s,%s,%s,%s,%s,%s,%s,%s\n" % (ts, g["gpu"], g["name"], g["util"], g["mem_used"],
                                                       g["mem_total"], g["temp"], g["power"]))
        st = {"time": ts, "gpus": gpus, "pool": pool_state(pool), "camps": [camp_state(c) for c in camps]}
        for c in st["camps"]:
            c["claim"] = claims.get(c["name"], "")
        if now - last_tokens > 60:
            out = sh([sys.executable, str(ROOT / "cluster" / "token_count.py")] + [str(c) for c in camps])
            for line in out.splitlines():
                if line.strip():
                    tokens[line.split(":")[0]] = line.strip()
            st["tokens"] = tokens
            last_tokens = now
        tmp = LOG / "tsp_status.json.tmp"
        tmp.write_text(json.dumps(st, indent=1))
        os.replace(tmp, LOG / "tsp_status.json")
        lines = [ts + "  " + " | ".join("%s util=%s%% mem=%s/%s MiB" % (g["gpu"], g["util"], g["mem_used"], g["mem_total"])
                                        for g in gpus)]
        p = st["pool"]
        hb = p.get("pool.hb") or {}
        lines.append("pool: queued=%s running=%s done=%s live=%s gpu_free=%s/%s" % (
            p.get("queue"), p.get("running"), p.get("done"), hb.get("live"), hb.get("gpu_free"), hb.get("gpu_total")))
        for c in st["camps"]:
            lines.append("%-7s v%-3s evals=%-4s refmin=%-8s fails=%s | %s" % (
                c["name"], c.get("version", "?"), c.get("evals", "?"), c.get("ref_min", "-"),
                c.get("recent_failures", 0), (c.get("claim") or c.get("drive_tail", ""))[-110:]))
        (LOG / "tsp_status.txt").write_text("\n".join(lines) + "\n")
        if (pool / "STOP").exists() or (ROOT / "logs" / "tsp_monitor.stop").exists():
            break
        time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
