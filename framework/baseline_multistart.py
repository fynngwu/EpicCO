#!/usr/bin/env python3
"""4-core multi-start LKH baseline: four independent single-core LKH runs per instance.

The four runs share the per-instance budget T(n)=0.4n and execute in parallel on
four physical cores; the best verified tour wins.  This is the resource-scaling
baseline, not an algorithm: it shows what four cores of plain LKH buy.

  python3 framework/baseline_multistart.py --dev data/tsp/dev10 --seeds 1 2 --workers 4
"""
import argparse
import json
import os
import statistics
import sys
from pathlib import Path

FW = Path(__file__).resolve().parent
ROOT = FW.parent
sys.path.insert(0, str(FW))
import executor  # noqa: E402
import problems.tsp as P  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", default=str(ROOT / "data" / "tsp" / "dev10"))
    ap.add_argument("--solver", default=str(ROOT / "upstream" / "lkh3" / "solver"))
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2])
    ap.add_argument("--starts", type=int, default=4)
    ap.add_argument("--out", default=str(ROOT / "results" / "baseline_multistart"))
    ap.add_argument("--core-offset", type=int, default=0)
    a = ap.parse_args()
    dev, out = Path(a.dev), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cores = executor.physical_cores()
    if len(cores) < a.starts:
        raise SystemExit("need %d physical cores, have %d" % (a.starts, len(cores)))
    solver = Path(a.solver).resolve()
    table = []
    for inst in sorted(dev.glob("*.tsp")):
        n = P.size(str(inst))
        T = P.time_limit(n)
        jobs = [{"bindir": solver.parent, "inst_path": str(inst), "outdir": str(out / inst.stem),
                 "seed": 100 * sd + k, "T": T, "opts": {"k": 12}, "cpus": 1,
                 "cores": [cores[(a.core_offset + k) % len(cores)]], "tag": "ms"}
                for sd in a.seeds for k in range(a.starts)]
        rows = executor.run_many(P, jobs, a.starts, tag="ms")
        ok = [r for r in rows if r["ok"]]
        costs = [r["cost"] for r in ok]
        by_seed = {}
        for r in ok:
            by_seed.setdefault(r["seed"] // 100, []).append(r["cost"])
        best_by_seed = {sd: min(v) for sd, v in sorted(by_seed.items())}
        table.append({"instance": inst.stem, "size": n, "T": T, "starts": a.starts,
                      "valid": len(ok), "best": min(costs) if costs else None,
                      "best_by_seed": best_by_seed,
                      "mean_best": statistics.fmean(best_by_seed.values()) if best_by_seed else None,
                      "median": statistics.median(costs) if costs else None,
                      "runs": [{k: r[k] for k in ("seed", "ok", "cost", "elapsed", "msg")} for r in rows]})
        print("%-16s best=%s valid=%d/%d" % (inst.stem, table[-1]["best"], len(ok), len(rows)), flush=True)
    (out / "multistart.json").write_text(json.dumps(table, indent=1))
    print("wrote", out / "multistart.json")


if __name__ == "__main__":
    main()
