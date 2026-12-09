#!/usr/bin/env python3
"""Calibrate reference solvers on a frozen instance set at the unified budget.

Every run uses framework/executor.py: same T(n)=0.4n budget, timeout, tour
verification, exit-code check and anytime-progress validation as probe/eval and
the final test.  Calibration reduces cost with fewer seeds, never a shorter
per-instance budget.

  python3 framework/calibrate.py --dev data/tsp/dev10 \
      --solver lkh=upstream/lkh3/solver --seeds 1 2 3 4 --workers 4 \
      --write-bks

Writes <out>/runs.json and <out>/report.md, and with --write-bks replaces the
per-instance reference in <dev>/bks.json with the best cost reached by the
reference solver inside the budget.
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
    ap.add_argument("--solver", action="append", required=True, help="name=path (repeatable)")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--starts", type=int, default=None, help="extra -starts for GPU solvers")
    ap.add_argument("--gpu", type=int, default=None, help="run every solver on this exclusive GPU")
    ap.add_argument("--core-offset", type=int, default=0, help="first physical core for this job")
    ap.add_argument("--out", default=str(ROOT / "results" / "calibration"))
    ap.add_argument("--write-bks", action="store_true")
    a = ap.parse_args()

    dev = Path(a.dev)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    insts = sorted(dev.glob("*.tsp"))
    cores = executor.physical_cores()
    if len(cores) < a.workers:
        raise SystemExit("need %d physical cores, have %d" % (a.workers, len(cores)))
    solvers = []
    for spec in a.solver:
        name, _, path = spec.partition("=")
        if not Path(path).exists():
            raise SystemExit("missing solver %s" % path)
        solvers.append((name, Path(path)))

    runs = {}
    for name, solver in solvers:
        per = {}
        jobs = []
        for inst in insts:
            n = P.size(str(inst))
            for i, seed in enumerate(a.seeds):
                opts = {"k": 12}
                if a.starts:
                    opts["starts"] = a.starts
                jobs.append({"bindir": solver.parent, "inst_path": str(inst),
                             "outdir": str(out / name / inst.stem), "seed": seed, "opts": opts,
                             "cpus": 1, "gpu": a.gpu, "cores": [cores[(a.core_offset + i) % len(cores)]], "tag": name})
        rows = executor.run_many(P, jobs, a.workers, tag=name)
        for r in rows:
            per.setdefault(r["instance"], []).append(r)
        runs[name] = per
        print("%s: %d runs, %d valid" % (name, len(rows), sum(1 for r in rows if r["ok"])), flush=True)

    # Per-instance: best/median/mean over seeds, spread, and budget usage.
    table = []
    for inst in insts:
        name = inst.stem
        n = P.size(str(inst))
        row = {"instance": name, "size": n, "T": P.time_limit(n), "solvers": {}}
        for sname, per in runs.items():
            rs = per.get(name, [])
            ok = [r for r in rs if r["ok"]]
            costs = [r["cost"] for r in ok]
            row["solvers"][sname] = {
                "valid": len(ok), "runs": len(rs),
                "best": min(costs) if costs else None,
                "median": statistics.median(costs) if costs else None,
                "mean": statistics.fmean(costs) if costs else None,
                "spread_pct": (100.0 * (max(costs) - min(costs)) / min(costs)) if len(costs) > 1 else 0.0,
                "elapsed_mean": statistics.fmean([r["elapsed"] for r in ok]) if ok else None,
                "progress_streaming": all(r["progress_streaming"] for r in ok) if ok else False,
            }
        table.append(row)

    ref_name = solvers[0][0]
    if a.write_bks:
        bks = json.loads((dev / "bks.json").read_text())
        for row in table:
            b = row["solvers"][ref_name]["best"]
            if b is not None:
                bks[row["instance"]] = b
        (dev / "bks.json").write_text(json.dumps(bks, indent=1))

    (out / "runs.json").write_text(json.dumps(
        {"budget_rule": "T(n)=0.4*n", "seeds": a.seeds, "table": table,
         "runs": {k: {i: v for i, v in d.items()} for k, d in runs.items()}}, indent=1, default=str))

    lines = ["# Calibration at T(n)=0.4n", "",
             "| instance | n | T(s) | " + " | ".join(n for n, _ in solvers) + " |",
             "|---|---|---|" + "---|" * len(solvers)]
    for row in table:
        cells = []
        for sname, _ in solvers:
            d = row["solvers"][sname]
            cells.append("%s (%d/%d, spread %.3f%%)" % (d["best"], d["valid"], d["runs"], d["spread_pct"]))
        lines.append("| %s | %d | %.0f | %s |" % (row["instance"], row["size"], row["T"], " | ".join(cells)))
    (out / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
