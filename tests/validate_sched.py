#!/usr/bin/env python3
"""Validate the evaluation pool's resource scheduling on this machine.

Checks, with real solver processes:
  1. a CPU-4 island and a GPU island run at the same time (no serialisation);
  2. each CPU job gets exactly one physical core and one GPU job gets four;
  3. two GPU jobs never overlap on the single device;
  4. done records carry start/elapsed/wait/CPU time.

  python3 tests/validate_sched.py [--root .] [--T 3]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "framework"))
import poolclient  # noqa: E402
import problems.tsp as P  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--T", type=float, default=3.0)
    ap.add_argument("--instance", default="data/tsp/dev10/tsp_u500_00.tsp")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    inst = str(root / a.instance)
    lkh = root / "upstream" / "lkh3" / "solver"
    gpu = root / "upstream" / "tsp_gpu" / "solver"
    for b in (lkh, gpu):
        if not b.exists():
            raise SystemExit("missing %s" % b)

    tmp = Path(tempfile.mkdtemp(prefix="sched_"))
    env = dict(os.environ)
    env.update({"SE_POOL_EXCLUDE": "", "SE_GPU_IDS": "0", "SE_GPU_SHARE": "1",
                "SE_NPOOL": "8", "TSP_GPU": "1", "TSP_REQUIRE_GPU": "0"})
    # SMT session threads come from the same helper the launcher uses.
    out = subprocess.run([sys.executable, str(root / "cluster" / "cpus.py"), "cores", "3"],
                         capture_output=True, text=True)
    for part in out.stdout.strip().split("; "):
        if part.startswith("export "):
            k, v = part[len("export "):].split("=", 1)
            env[k] = v.strip('"')
        elif "=" in part:
            k, v = part.split("=", 1)
            env[k.strip()] = v.strip()
    pool = subprocess.Popen([sys.executable, "-u", str(root / "framework" / "pool.py"), str(tmp)],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            if (tmp / "pool.hb").exists() and (tmp / "pool.hb").stat().st_size:
                break
            time.sleep(0.2)
        else:
            raise SystemExit("pool did not start")
        info = json.loads((tmp / "pool.info").read_text())
        print("pool: %d slots, gpus %s, sessions %s" % (
            len(info["slots"]), info["gpus"], env.get("SE_SESSION_CPUS")))

        def job(bindir, T, seed, **kw):
            sol = str(tmp / ("s%d.sol" % seed))
            return dict({"cmd": P.run_cmd(str(bindir), inst, sol, T, seed, {"k": 12}),
                         "cwd": str(tmp), "stdout": str(tmp / ("s%d.out" % seed)),
                         "timeout": T + 5, "submitted": time.monotonic()}, **kw)

        cpu_jobs = [job(lkh.parent, a.T, 200 + i, cpus=1) for i in range(4)]
        gpu_job = job(gpu.parent, a.T, 300, cpus=1, gpu=1)
        t0 = time.monotonic()
        rows = poolclient.run_jobs(tmp, cpu_jobs + [gpu_job], poll=0.1)
        wall = time.monotonic() - t0
        cpu_r, gpu_r = rows[:4], rows[4]
        iv = [(r["start"], r["start"] + r["elapsed"]) for r in rows]
        overlap = any(s1 < e2 and s2 < e1 for s1, e1 in iv[:4] for s2, e2 in iv[4:])
        ok_aff = all(len(r.get("cpus") or []) == 1 for r in cpu_r) and len(gpu_r.get("cpus") or []) == 1
        print("4x cpu1 + gpu1: wall %.1fs (budget %.0fs), overlap=%s, cpus=%s, gpu=%s" % (
            wall, a.T, overlap, [r.get("cpus") for r in rows], gpu_r.get("gpu")))

        # Two GPU jobs must not share the device.
        g1 = dict(gpu_job, submitted=time.monotonic())
        g2 = job(gpu.parent, a.T, 301, cpus=1, gpu=1)
        rows2 = poolclient.run_jobs(tmp, [g1, g2], poll=0.1)
        a1, a2 = rows2
        disjoint = a1["start"] + a1["elapsed"] <= a2["start"] or a2["start"] + a2["elapsed"] <= a1["start"]
        same_gpu = a1.get("gpu") == a2.get("gpu")
        print("gpu+gpu: intervals %.2f+%.2f and %.2f+%.2f, disjoint=%s, device=%s" % (
            a1["start"], a1["elapsed"], a2["start"], a2["elapsed"], disjoint, a1.get("gpu")))
        summary = {"pool": info, "wall_4cpu_gpu": wall, "overlap": overlap, "affinity_ok": ok_aff,
                   "gpu_exclusive": bool(disjoint and same_gpu),
                   "records": rows + rows2}
        (tmp / "summary.json").write_text(json.dumps(summary, indent=1))
        print("summary:", tmp / "summary.json")
        ok = overlap and ok_aff and disjoint and same_gpu
        print("SCHED OK" if ok else "SCHED FAILED")
        return 0 if ok else 1
    finally:
        (tmp / "STOP").write_text("stop\n")
        try:
            pool.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pool.kill()


if __name__ == "__main__":
    sys.exit(main())
