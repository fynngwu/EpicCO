#!/usr/bin/env python3
"""Aggregate baseline runs into one comparison table (dev set).

  python3 framework/baseline_table.py --root results --out results/baselines.md

Reads the calibrate.py run files and the multi-start file; every cost there was
independently verified by framework/problems.tsp.py.  The reference is LKH-1.
"""
import argparse
import json
import statistics
from pathlib import Path


def load(path):
    d = json.loads(Path(path).read_text())
    return d["runs"] if "runs" in d else d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="results")
    ap.add_argument("--out", default="results/baselines.md")
    a = ap.parse_args()
    root = Path(a.root)
    solvers = {}
    for name, p in (("lkh1", root / "calibration" / "runs.json"),
                    ("eax", root / "calibration_eax" / "runs.json"),
                    ("gpu", root / "calibration_gpu" / "runs.json")):
        if p.exists():
            d = load(p)
            per = d.get(name) or next(iter(d.values()))
            solvers[name] = {inst: [r for r in rows if r["ok"]] for inst, rows in per.items()}
    ms = root / "baseline_multistart" / "multistart.json"
    if ms.exists():
        # best-of-four per seed block, then mean over seeds (same seeds as lkh1)
        lkh4 = {}
        for r in json.loads(ms.read_text()):
            by = {}
            for x in r.get("runs", []):
                if x.get("ok") and x.get("cost") is not None:
                    by.setdefault(x["seed"] // 100, []).append(x["cost"])
            vals = [min(v) for v in by.values()]
            if vals:
                lkh4[r["instance"]] = [{"cost": statistics.fmean(vals), "ok": True, "elapsed": None}]
        solvers["lkh4"] = lkh4
    if "lkh1" not in solvers:
        raise SystemExit("no lkh1 calibration in %s" % root)
    insts = sorted(solvers["lkh1"])
    ref = {i: statistics.fmean([r["cost"] for r in solvers["lkh1"][i]]) for i in insts}
    table = []
    for name, per in solvers.items():
        gaps = {}
        for i in insts:
            cs = [r["cost"] for r in per.get(i, []) if r["cost"] is not None]
            if not cs:
                continue
            n = int(i.split("_")[1].lstrip("us")) if "_" in i else 0
            gaps.setdefault(n, []).append(100.0 * (statistics.fmean(cs) - ref[i]) / ref[i])
        table.append({"solver": name, "valid": sum(len(v) for v in per.values()),
                      "instances": sum(1 for i in insts if per.get(i)),
                      "gap_by_size": {str(k): statistics.fmean(v) for k, v in sorted(gaps.items())},
                      "gap_equal_size": statistics.fmean([statistics.fmean(v) for v in gaps.values()]) if gaps else None})
    lines = ["# Baselines at T(n)=0.4n (reference: LKH-1)", "",
             "| solver | valid runs | instances | mean equal-size gap vs LKH-1 (%) | by size |",
             "|---|---|---|---|---|"]
    for t in table:
        g = t["gap_equal_size"]
        lines.append("| %s | %d | %d | %s | %s |" % (
            t["solver"], t["valid"], t["instances"], ("%+.4f" % g) if g is not None else "n/a",
            ", ".join("n=%s %+.4f" % (k, v) for k, v in t["gap_by_size"].items())))
    Path(a.out).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
