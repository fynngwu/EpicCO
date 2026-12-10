"""Verify published T11 wall evidence and generate run and instance summaries."""

import argparse
import csv
import re
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from statistics import median

from screen import SECONDS, SEEDS, load, results, sha, signals

FRAMEWORK = Path(__file__).resolve().parents[3] / "framework"
sys.path.insert(0, str(FRAMEWORK))
from problems import tsp  # noqa: E402

PHASES = {
    "ascent_user_s": r"Ascent time = ([0-9.]+) sec\.",
    "preprocess_user_s": r"Preprocessing time = ([0-9.]+) sec\.",
    "native_run_user_s": r"^Run 1: Cost = \d+.*?Time = ([0-9.]+) sec\.",
}


def check(stage, directory, row, instance, reference):
    name, seed = row["name"], row["seed"]
    stem = f"{row['arm']}__{row['suite']}__{name}__s{seed}"
    logs = directory / "runs"
    sol = logs / (stem + ".sol")
    wall = load(logs / (stem + ".sol.wall.json"))
    parameters = dict(line.split(" = ", 1) for line in (logs / (stem + ".sol.par")).read_text().splitlines())
    assert parameters["SEED"] == str(seed) and parameters["RUNS"] == parameters["TRACE_LEVEL"] == "1", stem
    assert abs(float(parameters["TIME_LIMIT"]) - row["T"]) < 1e-9, stem
    assert "OPTIMUM" not in parameters and "MAX_TRIALS" not in parameters, stem
    assert row["protocol"] == wall["protocol"] == "tsp-wall-v1", stem
    assert row["gpu"] is None and not row["multi_core"], stem
    assert row["n"] == reference["n"] and row["reference_cost"] == reference["bks"], stem
    assert row["T"] == wall["budget"] and row["deadline_hit"] == wall["deadline_hit"], stem
    assert row["elapsed"] == wall["elapsed"] and row["observed_exit_s"] == wall["observed_exit_s"], stem
    assert 0 <= row["elapsed"] <= min(SECONDS, row["T"]), stem
    if stage == "reused-t10":
        assert row["ok"] and wall["rc"] == 0 and not wall["deadline_hit"] and row["elapsed"] < row["T"], stem
    else:
        assert 0 <= SECONDS - row["T"] < 1e-9, stem
    trace = []
    for seconds, path in wall["snapshots"]:
        assert 0 <= seconds <= row["T"], stem
        saved = Path(path)
        local = logs / saved.parent.name / saved.name
        assert local.is_file(), local
        snapshot = tsp.verify(instance, local)
        if snapshot["ok"] and (not trace or snapshot["cost"] < trace[-1][1]):
            trace.append([seconds, snapshot["cost"]])
    assert trace == row["trace"], stem
    reached = next((t for t, cost in trace if cost <= reference["bks"]), None) if row["ok"] else None
    assert row["time_to_reference_s"] == reached, stem
    if row["ok"]:
        verified = tsp.verify(instance, sol)
        assert verified["ok"] and verified["cost"] == row["cost"] == trace[-1][1], stem
        assert row["cost"] >= row["reference_cost"], stem
    cost = row["cost"]
    gap = 100 * (cost - reference["bks"]) / reference["bks"] if cost is not None else None
    log = (logs / (stem + ".log")).read_text()
    phase = {key: float(match[1]) if (match := re.search(pattern, log, re.M)) else None
             for key, pattern in PHASES.items()}
    if row["ok"] and wall["rc"] == 0:
        native = re.search(r"^Run 1: Cost = (\d+)", log, re.M)
        assert native and int(native[1]) == cost, stem
    slow, late, gap_positive = signals(row)
    return {
        "instance": name, "n": row["n"], "dataset": reference.get("dataset", "TSPLIB95"),
        "seed": seed, "stage": stage, "budget_s": round(row["T"], 9), "verified": row["ok"],
        "natural_exit": wall["rc"] == 0 and not wall["deadline_hit"], "deadline_hit": wall["deadline_hit"],
        "exit_rc": wall["rc"], "wall_s": row["elapsed"], "observed_exit_s": row["observed_exit_s"],
        "pool_cpu_s": row["cpu_s"], "first_tour_s": trace[0][0] if trace else None,
        "first_final_cost_s": trace[-1][0] if row["ok"] else None, "final_cost": cost,
        "reference_cost": reference["bks"], "gap_pct": gap, "time_to_reference_s": row["time_to_reference_s"],
        "wall_gt_60": slow, "first_final_gt_30": late, "gap_positive": gap_positive,
        "hard": (slow and late) or gap_positive, "message": row["msg"], **phase,
    }


def summarize_runs(by_name):
    summary = []
    for name, rows in by_name.items():
        seed1, *repeats = rows
        assert seed1["seed"] == SEEDS[0], name
        assert tuple(row["seed"] for row in repeats) in ((), SEEDS[1:]), name
        assert bool(repeats) == any(seed1[key] for key in ("wall_gt_60", "first_final_gt_30", "gap_positive")), name
        verified = [row for row in rows if row["verified"]]
        hard = sum(row["hard"] for row in rows)
        if len(verified) < len(rows):
            status = "incomplete"
        elif len(rows) < len(SEEDS):
            status = "screened-out"
        elif hard == 3:
            status = "stable"
        elif hard == 2:
            status = "majority-only"
        else:
            status = "unstable"
        summary.append({
            "instance": name, "n": seed1["n"], "dataset": seed1["dataset"], "status": status,
            "seeds_run": len(rows), "seeds_verified": len(verified), "hard_seeds": hard,
            "positive_gap_seeds": sum(row["gap_positive"] for row in rows),
            "both_timing_seeds": sum(row["wall_gt_60"] and row["first_final_gt_30"] for row in rows),
            "deadline_seeds": sum(row["deadline_hit"] for row in rows),
            "median_wall_s": median(row["wall_s"] for row in rows),
            "median_first_final_cost_s": median(row["first_final_cost_s"] for row in verified) if verified else None,
            "median_gap_pct": median(row["gap_pct"] for row in verified) if verified else None,
        })
    ranks = {status: rank for rank, status in enumerate(
        ("stable", "majority-only", "unstable", "screened-out", "incomplete"))}
    return sorted(summary, key=lambda row: (ranks[row["status"]], -row["positive_gap_seeds"],
                  -row["both_timing_seeds"], -(row["median_gap_pct"] or 0),
                  -(row["median_first_final_cost_s"] or 0), -row["median_wall_s"], row["instance"]))


def audit(root, t10):
    inventory = {row["name"]: row for row in load(root / "inventory.json") if row["eligible"]}
    provenance = load(root / "provenance.json")
    assert sha((t10 / "results.jsonl").read_bytes()) == provenance["t10_results_sha256"]
    stages = [("reused-t10", t10)]
    stages.extend((name, root / name) for name in ("screening", "validation-t10", "validation"))
    if (root / "supplement-inventory.json").exists():
        supplementary = load(root / "supplement-inventory.json")
        assert not inventory.keys() & {row["name"] for row in supplementary}
        inventory.update((row["name"], row) for row in supplementary)
        stages.extend((path.name, path) for path in sorted(root.glob("supplement-*")) if path.is_dir())
    for name, info in inventory.items():
        instance = root / "instances" / f"{name}.tsp"
        assert sha(instance.read_bytes()) == info["sha256"] and tsp.size(instance) == info["n"], name
    rows = []
    for stage, directory in stages:
        if stage != "reused-t10":
            spec = load(directory / "spec.json")
            expected = {(name, seed) for name, suite in spec["suites"].items() for seed in suite["seeds"]}
        runs = results(directory / "results.jsonl") if (directory / "results.jsonl").exists() else []
        if stage != "reused-t10":
            assert len(runs) == len(expected) and {(r["name"], r["seed"]) for r in runs} == expected, stage
        for row in runs:
            name = row["name"]
            rows.append(check(stage, directory, row, root / "instances" / f"{name}.tsp", inventory[name]))
    ordered = sorted(rows, key=lambda row: (row["dataset"], row["n"], row["instance"], row["seed"]))
    by_name = defaultdict(list)
    for row in ordered:
        by_name[row["instance"]].append(row)
    assert by_name.keys() == inventory.keys()
    return ordered, summarize_runs(by_name)


def coordinate_overlaps(root, summary):
    points = {row["instance"]: set(tsp.parse(root / "instances" / f"{row['instance']}.tsp").values())
              for row in summary}
    overlaps = []
    for a, b in combinations(sorted(points), 2):
        shared = len(points[a] & points[b])
        smaller = min(len(points[a]), len(points[b]))
        if shared / smaller >= 0.10:
            overlaps.append({"instance_a": a, "instance_b": b, "shared_coordinates": shared,
                             "smaller_unique_coordinates": smaller, "pct_smaller": 100 * shared / smaller})
    return overlaps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("t10_baseline", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    runs, selection = audit(args.root, args.t10_baseline)
    tables = {"baseline-summary.csv": runs, "selection.csv": selection,
              "coordinate-overlaps.csv": coordinate_overlaps(args.root, selection)}
    for file, rows in tables.items():
        if not rows:
            continue
        with (args.output / file).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
