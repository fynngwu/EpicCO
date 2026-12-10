"""Recheck the T09 holdout using the SHA-256-pinned TSPLIB inputs and saved tours.

Usage: python3 audit_holdout.py <instances-dir> <extracted-runs-dir>
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from statistics import mean, median

EVIDENCE = Path(__file__).resolve().parent
FRAMEWORK = EVIDENCE.parents[2] / "framework"
sys.path.insert(0, str(FRAMEWORK))

from problems import tsp
from tsp_protocol import PROTOCOL, time_to_target


def audit(instances, saved_runs):
    split = json.loads((FRAMEWORK / "tasks/tsp_lkh2_splits.json").read_text())
    pinned = {row["name"]: row for band in split for row in band["test"]}
    assert len(pinned) == 10
    for name, row in pinned.items():
        path = instances / f"{name}.tsp"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"], name
        assert tsp.size(path) == row["n"], name

    expected = {(arm, name, seed) for arm in ("original", "frozen-v0")
                for name in pinned for seed in (101, 102, 103)}
    data = [json.loads(line) for line in (EVIDENCE / "held-out/results.jsonl").read_text().splitlines()]
    runs = {(r["arm"], r["name"], r["seed"]): r for r in data}
    assert len(data) == len(runs) == len(expected) == 60
    assert runs.keys() == expected

    for (arm, name, seed), row in runs.items():
        label = f"{arm}__held-out__{name}__s{seed}"
        path = instances / f"{name}.tsp"
        tour = saved_runs / f"{label}.sol"
        clock = json.loads(tour.with_suffix(".sol.wall.json").read_text())
        assert row["ok"] and not row["multi_core"] and row["gpu"] is None, label
        assert row["reference_cost"] == pinned[name]["cost"], label
        assert row["protocol"] == clock["protocol"] == PROTOCOL, label
        assert row["T"] == clock["budget"] == tsp.time_limit(row["n"]), label
        assert row["elapsed"] == clock["elapsed"], label
        assert row["observed_exit_s"] == clock["observed_exit_s"], label
        final = tsp.verify(path, tour)
        assert final["ok"] and final["cost"] == row["cost"], label
        trace = []
        for timestamp, original_path in clock["snapshots"]:
            assert 0 <= timestamp <= row["T"], label
            # The archived manifest stores absolute paths on the evaluation host.
            archived_path = Path(original_path)
            snapshot = saved_runs / archived_path.parent.name / archived_path.name
            result = tsp.verify(path, snapshot)
            if result["ok"] and (not trace or result["cost"] < trace[-1][1]):
                trace.append([timestamp, result["cost"]])
        assert trace == row["trace"] and trace[-1][1] == row["cost"], label
        assert time_to_target(row, row["reference_cost"]) == row["time_to_reference_s"], label

    for arm in ("original", "frozen-v0"):
        rows = [r for r in data if r["arm"] == arm]
        print(json.dumps({
            "arm": arm,
            "verified": len(rows),
            "optimal_hits": sum(r["cost"] == r["reference_cost"] for r in rows),
            "mean_gap_pct": mean(100 * (r["cost"] - r["reference_cost"]) / r["reference_cost"] for r in rows),
            "median_solver_wall_s": median(r["elapsed"] for r in rows),
        }))
    pairs = [(row, runs["frozen-v0", name, seed])
             for (arm, name, seed), row in runs.items() if arm == "original"]
    print(json.dumps({
        "pairs": len(pairs),
        "cost_ties": sum(a["cost"] == b["cost"] for a, b in pairs),
        "median_wall_seconds_saved_to_original_final_cost": median(
            time_to_target(a, a["cost"]) - time_to_target(b, a["cost"]) for a, b in pairs
        ),
    }))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instances", type=Path)
    parser.add_argument("saved_runs", type=Path)
    args = parser.parse_args()
    audit(args.instances, args.saved_runs)
