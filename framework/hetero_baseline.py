#!/usr/bin/env python3
"""Baseline measurements on the frozen dev10 set at the unified budget T(n)=0.4n.

  1. original LKH, one physical core (reference values from the frozen bks.json);
  2. LKH with 4 independent starts on 4 physical cores (resource-scaling baseline);
  3. the fixed CUDA ILS, one GPU, 64 starts (algorithm baseline).

Every run goes through framework/executor.py, so validity (exit code, timeout,
tour, independently recomputed cost, anytime progress) is decided exactly as in
probe/eval/final test.  Invalid runs are counted, never hidden.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "framework"))
import executor  # noqa: E402
import problems.tsp as P  # noqa: E402

DEV = ROOT / "data" / "tsp" / "dev10"
OUT = ROOT / "results" / "hetero_baseline"
LKH = ROOT / "upstream" / "lkh3" / "solver"
GPU = ROOT / "upstream" / "tsp_gpu" / "solver"
WORKERS = 4
STARTS = 64


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if not LKH.exists():
        raise SystemExit("missing %s (run upstream/lkh3/setup.sh && make)" % LKH)
    bks = json.loads((DEV / "bks.json").read_text())
    insts = sorted(DEV.glob("*.tsp"))
    phys = executor.physical_cores()
    if len(phys) < WORKERS:
        raise SystemExit("need %d physical cores, have %d" % (WORKERS, len(phys)))
    cores = phys[:WORKERS]
    report = {"budget_rule": "T(n) = 0.4*n seconds per run (no cap)", "instances": len(insts),
              "cpu1_reference": bks, "cpu4": {}, "gpu": {}}

    # CPU-4: four independent LKH starts, one per physical core, best tour wins.
    for inst in insts:
        jobs = [{"bindir": LKH.parent, "inst_path": str(inst), "outdir": str(OUT / "cpu4" / inst.stem),
                 "seed": s, "opts": {"k": 12}, "cpus": 1, "cores": [c], "tag": "cpu4"}
                for s, c in zip([101, 102, 103, 104], cores)]
        rs = executor.run_many(P, jobs, WORKERS)
        ok = [r for r in rs if r["ok"]]
        report["cpu4"][inst.stem] = {"cost": min((r["cost"] for r in ok), default=None), "runs": rs,
                                     "valid": len(ok), "size": P.size(str(inst))}
        print("cpu4 %-16s best=%s valid=%d/%d" % (inst.stem, report["cpu4"][inst.stem]["cost"],
                                                  len(ok), len(rs)), flush=True)

    # GPU ILS: one process, exclusive GPU, 64 starts.
    if GPU.exists():
        for inst in insts:
            r = executor.run_local(P, GPU.parent, inst, OUT / "gpu" / inst.stem, 1,
                                   opts={"starts": STARTS, "k": 12}, cpus=1, gpu=0, tag="gpu")
            report["gpu"][inst.stem] = r
            print("gpu  %-16s cost=%s ok=%s %s" % (inst.stem, r["cost"], r["ok"], r["msg"]), flush=True)

    def gap(cost, ref):
        return None if cost is None or not ref else 100.0 * (cost - ref) / ref

    for key in ("cpu4", "gpu"):
        gs = []
        for name, r in report[key].items():
            c = r.get("cost")
            g = gap(c, bks.get(name))
            r["gap_pct"] = g
            if g is not None:
                gs.append(g)
        report[key + "_mean_gap_pct"] = mean(gs)
        by = {}
        for name, r in report[key].items():
            if r.get("gap_pct") is not None:
                by.setdefault(r["size"], []).append(r["gap_pct"])
        report[key + "_gap_by_size"] = {str(k): mean(v) for k, v in sorted(by.items())}

    (OUT / "baseline.json").write_text(json.dumps(report, indent=1, default=str))
    lines = ["# Heterogeneous TSP baselines", "",
             "| solver | mean gap vs LKH CPU-1 (%) | by size |", "|---|---|---|"]
    for key, label in (("cpu4", "LKH 4-start on 4 cores"), ("gpu", "CUDA ILS %d starts, 1 GPU" % STARTS)):
        lines.append("| %s | %s | %s |" % (
            label, "%.4f" % report[key + "_mean_gap_pct"] if report[key + "_mean_gap_pct"] is not None else "n/a",
            ", ".join("n=%s %+.4f" % (k, v) for k, v in report[key + "_gap_by_size"].items())))
    (OUT / "baseline.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
