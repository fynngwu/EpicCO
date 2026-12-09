#!/usr/bin/env python3
"""Short baseline measurements for the heterogeneous TSP research.

Measures, on the frozen dev10 set with the official per-instance budget:
  1. original LKH, one core (reference values from the frozen bks.json);
  2. LKH with 4 independent starts on 4 physical cores (resource-scaling baseline);
  3. the existing CUDA ILS seed, one core + one GPU, 16 starts (algorithm baseline).

The GPU seed is known to have a concurrency bug; invalid tours are counted, not
hidden.  Every tour is verified by problems/tsp.py, never by the solver's report.

Run after the LKH campaign has stopped:
  source cluster/env.sh; python3 framework/hetero_baseline.py
"""
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "framework"))
import problems.tsp as P  # noqa: E402

DEV = ROOT / "data" / "tsp" / "dev10"
OUT = ROOT / "results" / "hetero_baseline"
LKH = ROOT / "upstream" / "lkh3" / "solver"
GPU = ROOT / "upstream" / "tsp_gpu" / "solver"
WORKERS = 4
STARTS = 16


def slots():
    seen = {}
    for c in sorted(os.sched_getaffinity(0)):
        try:
            sib = open("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list" % c).read().strip()
        except OSError:
            sib = str(c)
        seen.setdefault(sib, c)
    return sorted(seen.values())


def run(solver, inst, outdir, T, seed, extra=(), cores=None, gpu=None):
    outdir.mkdir(parents=True, exist_ok=True)
    sol = outdir / ("s%d.tour" % seed)
    prog = Path(str(sol) + ".PG.csv")
    cmd = [str(solver), str(inst), str(sol), "-t", "%.2f" % T, "-seed", str(seed), "-progress", str(prog)] + list(extra)
    env = dict(os.environ)
    if gpu is not None:
        env["CUDA_VISIBLE_DEVICES"] = str(gpu)
    pre = (lambda cs=cores: os.sched_setaffinity(0, set(cs))) if cores else None
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=T + 120, env=env, preexec_fn=pre)
        rc = r.returncode
    except subprocess.TimeoutExpired:
        rc = -1
    el = time.time() - t0
    v = P.verify(str(inst), str(sol))
    return {"instance": inst.stem, "size": P.size(str(inst)), "seed": seed, "cost": v["cost"],
            "ok": bool(v["ok"]), "msg": v["msg"], "elapsed": round(el, 2), "rc": rc}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if not LKH.exists():
        raise SystemExit("missing %s (run upstream/lkh3/setup.sh && make)" % LKH)
    bks = json.loads((DEV / "bks.json").read_text())
    insts = sorted(DEV.glob("*.tsp"))
    phys = slots()
    if len(phys) < WORKERS:
        raise SystemExit("need %d physical cores, have %d" % (WORKERS, len(phys)))
    cores = phys[:WORKERS]
    report = {"budget_rule": "max(1,min(30,n/200)) s", "instances": len(insts),
              "cpu1_reference": bks, "cpu4": {}, "gpu16": {}}

    # CPU-4: four independent LKH starts, one per physical core, best tour wins.
    t0 = time.time()
    for inst in insts:
        T = P.time_limit(P.size(str(inst)))
        seeds = [101, 102, 103, 104]
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            rs = list(ex.map(lambda sc: run(LKH, inst, OUT / "cpu4" / inst.stem, T, sc[0], ("-k", "12"),
                                            cores=[sc[1]]), list(zip(seeds, cores))))
        ok = [r for r in rs if r["ok"]]
        best = min((r["cost"] for r in ok), default=None)
        report["cpu4"][inst.stem] = {"cost": best, "runs": rs,
                                     "valid": len(ok), "size": P.size(str(inst))}
        print("cpu4 %-16s best=%s valid=%d/%d" % (inst.stem, best, len(ok), len(rs)), flush=True)
    report["cpu4_wall_s"] = round(time.time() - t0, 1)

    # GPU seed: one process, one GPU, 16 starts; invalid tours are counted.
    if GPU.exists():
        t0 = time.time()
        for inst in insts:
            T = P.time_limit(P.size(str(inst)))
            r = run(GPU, inst, OUT / "gpu16" / inst.stem, T, 1, ("-starts", str(STARTS), "-k", "12"), gpu=0)
            report["gpu16"][inst.stem] = r
            print("gpu16 %-16s cost=%s ok=%s %s" % (inst.stem, r["cost"], r["ok"], r["msg"]), flush=True)
        report["gpu16_wall_s"] = round(time.time() - t0, 1)

    def gap(cost, ref):
        return None if cost is None or not ref else 100.0 * (cost - ref) / ref

    for key in ("cpu4", "gpu16"):
        gs = []
        for name, r in report[key].items():
            c = r.get("cost") if isinstance(r, dict) else None
            g = gap(c, bks.get(name))
            if isinstance(r, dict):
                r["gap_pct"] = g
            if g is not None:
                gs.append(g)
        report[key + "_mean_gap_pct"] = (sum(gs) / len(gs)) if gs else None
        by = {}
        for name, r in report[key].items():
            if isinstance(r, dict) and r.get("gap_pct") is not None:
                by.setdefault(r["size"], []).append(r["gap_pct"])
        report[key + "_gap_by_size"] = {str(k): sum(v) / len(v) for k, v in sorted(by.items())}

    (OUT / "baseline.json").write_text(json.dumps(report, indent=1))
    lines = ["# Heterogeneous TSP baselines", "",
             "| solver | mean gap vs LKH CPU-1 (%) | by size |", "|---|---|---|"]
    for key, label in (("cpu4", "LKH 4-start on 4 cores"), ("gpu16", "CUDA ILS 16 starts, 1 GPU")):
        lines.append("| %s | %s | %s |" % (
            label, "%.4f" % report[key + "_mean_gap_pct"] if report[key + "_mean_gap_pct"] is not None else "n/a",
            ", ".join("n=%s %+.4f" % (k, v) for k, v in report[key + "_gap_by_size"].items())))
    (OUT / "baseline.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
