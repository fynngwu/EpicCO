#!/usr/bin/env python3
"""Freeze the LKH baseline on the ten development instances.

Runs the original solver (upstream/lkh3) with the official per-instance time
limit and the calibration seeds, verifies every tour independently, and writes
the best cost per instance into data/tsp/dev10/bks.json.  This file is the
fixed reference every island is scored against.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "framework" / "problems"))
import tsp  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--solver", default=None)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--dev", default="data/tsp/dev10")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    dev = root / args.dev
    solver = Path(args.solver) if args.solver else root / "upstream" / "lkh3" / "src" / "solver"
    if not solver.exists():
        sys.exit("solver not built: %s (run make -f Makefile.epicco in upstream/lkh3/src)" % solver)
    manifest = json.loads((dev / "manifest.json").read_text())
    bks_path = dev / "bks.json"
    out = {}
    print("%-14s %5s %6s %12s %12s" % ("instance", "n", "T(s)", "best", "per-seed"))
    for m in manifest:
        name, n = m["name"], m["n"]
        T = tsp.time_limit(n)
        costs = []
        for seed in args.seeds:
            sol = Path("/tmp") / ("base_%s_s%d.tour" % (name, seed))
            cmd = [str(solver), str(dev / (name + ".tsp")), str(sol), "-t", "%.2f" % T,
                   "-seed", str(seed), "-progress", str(sol) + ".PG.csv"]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=T + 120)
            v = tsp.verify(str(dev / (name + ".tsp")), str(sol))
            if r.returncode != 0 or not v["ok"]:
                sys.exit("baseline failed for %s seed %d: rc=%d %s %s" % (
                    name, seed, r.returncode, v["msg"], (r.stderr or "")[-300:]))
            costs.append(v["cost"])
        out[name] = min(costs)
        print("%-14s %5d %6.2f %12d %s" % (name, n, T, out[name], costs))
    tmp = bks_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, indent=1))
    tmp.replace(bks_path)
    (dev / "baseline.json").write_text(json.dumps(
        {"seeds": args.seeds, "solver": str(solver.relative_to(root)),
         "time_limit": "max(1, min(30, n/200))", "costs": out}, indent=1))
    print("wrote", bks_path)


if __name__ == "__main__":
    main()
