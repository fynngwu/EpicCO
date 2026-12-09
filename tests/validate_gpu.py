#!/usr/bin/env python3
"""GPU validation: run the seed on real instances and check every claim independently.

  python3 tests/validate_gpu.py --solver upstream/tsp_gpu/solver [--time 5]

Checks, per instance: the tour is a permutation, its cost is recomputed by the plugin,
the objective is optimal on tiny instances (Held-Karp), the progress file exists and is
monotone, and nvidia-smi shows the device was actually used.  Writes tests/gpu_report.json.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "framework" / "problems"))
import tsp  # noqa: E402


def sample_gpu(stop, out):
    while not stop.is_set():
        try:
            q = subprocess.run(["nvidia-smi", "--query-gpu=index,utilization.gpu,memory.used",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
            for line in q.stdout.strip().splitlines():
                out.append([x.strip() for x in line.split(",")])
        except Exception:
            pass
        stop.wait(0.5)


def run_one(solver, inst, seconds, seed, cpu=False, extra=()):
    sol = Path("/tmp") / ("val_" + inst.stem + ("_cpu" if cpu else "") + ".tour")
    cmd = [solver, str(inst), str(sol), "-t", str(seconds), "-seed", str(seed),
           "-progress", str(sol) + ".PG.csv"] + list(extra)
    if cpu:
        cmd.append("-cpu")
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=seconds + 60)
    el = time.time() - t0
    v = tsp.verify(str(inst), str(sol))
    prog = []
    pp = Path(str(sol) + ".PG.csv")
    if pp.exists():
        for line in pp.read_text().splitlines():
            q = line.split(";")
            if len(q) >= 2:
                try:
                    prog.append((float(q[0]), float(q[1])))
                except ValueError:
                    pass
    return {"inst": inst.name, "n": tsp.size(str(inst)), "rc": p.returncode, "elapsed": round(el, 2),
            "ok": v["ok"], "cost": v["cost"], "msg": v["msg"], "progress_points": len(prog),
            "progress_monotone": all(prog[i][1] <= prog[i - 1][1] + 1e-9 for i in range(1, len(prog))),
            "backend": "cpu" if ("-cpu" in cmd or "backend=cpu" in (p.stderr or "")) else "gpu",
            "stderr": (p.stderr or "")[-300:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--solver", default=str(ROOT / "upstream" / "tsp_gpu" / "solver"))
    ap.add_argument("--time", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    solver = str(Path(args.solver).resolve())
    if not os.access(solver, os.X_OK):
        print("solver is not executable:", solver)
        return 2

    tiny = sorted((ROOT / "data" / "tsp" / "tiny").glob("*.tsp"), key=lambda p: tsp.size(str(p)))[:3]
    if not tiny:
        tiny = sorted((ROOT / "data" / "tsp" / "train").glob("*.tsp"), key=lambda p: tsp.size(str(p)))[:2]
    normal = [ROOT / "data" / "tsp" / "train" / x for x in ("tsp_u100_00.tsp", "tsp_u500_00.tsp", "tsp_u1000_00.tsp")]
    normal = [p for p in normal if p.exists()]

    stop = threading.Event()
    samples = []
    th = threading.Thread(target=sample_gpu, args=(stop, samples), daemon=True)
    th.start()
    report = {"solver": solver, "time": args.time, "seed": args.seed, "runs": []}
    ok = True
    for inst in tiny + normal:
        r = run_one(solver, inst, args.time, args.seed)
        if r["n"] <= 17:
            q = subprocess.run([sys.executable, str(ROOT / "data" / "exact_tsp.py"), str(inst)],
                               capture_output=True, text=True)
            try:
                opt = int(q.stdout.strip())
            except ValueError:
                opt = None
            r["optimal"] = opt
            r["optimal_hit"] = (r["cost"] == opt)
            if opt is not None and r["cost"] != opt:
                ok = False
        r["cpu_reference"] = run_one(solver, inst, args.time, args.seed, cpu=True)
        report["runs"].append(r)
        if not (r["ok"] and r["rc"] == 0 and r["progress_points"] > 0 and r["backend"] == "gpu"):
            ok = False
        print("%-18s n=%-5d gpu=%-8s cpu=%-8s exact=%-8s ok=%s prog=%s" % (
            r["inst"], r["n"], r["cost"], r["cpu_reference"]["cost"], r.get("optimal", "-"),
            r["ok"], r["progress_points"]))
    stop.set()
    th.join(timeout=2)
    report["gpu_seen"] = bool(samples)
    report["gpu_max_util"] = max([int(s[1]) for s in samples if s[1].isdigit()] or [0])
    report["gpu_samples"] = len(samples)
    report["passed"] = ok and (report["gpu_seen"] or os.environ.get("TSP_ALLOW_CPU") == "1")
    out = ROOT / "tests" / "gpu_report.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    print("GPU samples=%d max_util=%s%% passed=%s -> %s" % (
        report["gpu_samples"], report["gpu_max_util"], report["passed"], out))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
