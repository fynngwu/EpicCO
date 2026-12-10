"""Recheck the published T10 baseline and reproduce its tables and quality plot.

Usage: python3 analyze.py <experiment-root> <output-dir>
The experiment root contains config.json, instances/ and baseline/runs/.
For the PNG, install matplotlib and pass --plot.
"""

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from pathlib import Path

FRAMEWORK = Path(__file__).resolve().parents[3] / "framework"
sys.path.insert(0, str(FRAMEWORK))

from problems import tsp

NATIVE_TRIAL = re.compile(r"^\*\s*(\d+): Cost = (\d+).*?Time = ([0-9.]+) sec\.", re.M)
NATIVE_RUN = re.compile(r"^Run 1: Cost = (\d+).*?Time = ([0-9.]+) sec\.", re.M)
PHASES = {
    "lower_bound": r"Lower bound = ([0-9.]+)",
    "ascent_user_s": r"Ascent time = ([0-9.]+) sec\.",
    "preprocess_user_s": r"Preprocessing time = ([0-9.]+) sec\.",
}


def checked_trace(instance, tour, clock):
    trace = []
    for timestamp, saved_path in clock["snapshots"]:
        assert 0 <= timestamp <= clock["budget"], tour
        path = Path(saved_path)
        result = tsp.verify(instance, tour.parent / path.parent.name / path.name)
        if result["ok"] and (not trace or result["cost"] < trace[-1][1]):
            trace.append([timestamp, result["cost"]])
    return trace


def summarize(root):
    config = json.loads((root / "config.json").read_text())
    bands = {r["name"]: (i, r) for i, band in enumerate(config["bands"], 1)
             for r in band["instances"]}
    baseline = root / "baseline"
    runs = [json.loads(line) for line in (baseline / "results.jsonl").read_text().splitlines()]
    assert len(runs) == len(bands) == len({r["name"] for r in runs}) == 10
    summary, traces = [], []
    for row in sorted(runs, key=lambda r: r["n"]):
        name, n = row["name"], row["n"]
        band, reference = bands[name]
        bks = reference["bks"]
        instance = root / "instances" / f"{name}.tsp"
        assert hashlib.sha256(instance.read_bytes()).hexdigest() == reference["sha256"], name
        assert tsp.size(instance) == n == reference["n"], name
        assert row["T"] == config["budget_s_per_node"] * n, name
        assert row["reference_cost"] == bks and row["seed"] == config["seed"], name
        assert row["protocol"] == config["protocol"] and row["gpu"] is None, name
        assert not row["multi_core"], name
        base = baseline / "runs" / f"lkh2-stock__tsplib-t10__{name}__s{row['seed']}"
        tour = base.with_suffix(".sol")
        clock = json.loads(base.with_suffix(".sol.wall.json").read_text())
        assert clock["budget"] == row["T"] and clock["elapsed"] == row["elapsed"], name
        assert clock["protocol"] == row["protocol"], name
        assert clock["deadline_hit"] == row["deadline_hit"], name
        trace = checked_trace(instance, tour, clock)
        assert trace == row["trace"], name
        if row["ok"]:
            final = tsp.verify(instance, tour)
            assert final["ok"] and final["cost"] == row["cost"] == trace[-1][1], name

        stdout = base.with_suffix(".log").read_text()
        final_run = NATIVE_RUN.search(stdout)
        if row["ok"] and clock["rc"] == 0:
            assert final_run and int(final_run[1]) == row["cost"], name
        trial = next((match for match in NATIVE_TRIAL.finditer(stdout)
                      if int(match[2]) == row["cost"]), None)
        phase = {}
        for metric, pattern in PHASES.items():
            value = re.search(pattern, stdout)
            phase[metric] = float(value[1]) if value else None

        cost = row["cost"]
        summary.append({
            "band": band, "instance": name, "n": n, "seed": row["seed"],
            "budget_s": round(row["T"], 10), "verified": row["ok"],
            "natural_exit": clock["rc"] == 0 and not clock["deadline_hit"],
            "deadline_hit": row["deadline_hit"], "exit_rc": clock["rc"],
            "solver_wall_s": row["elapsed"], "observed_exit_s": row["observed_exit_s"],
            "pool_cpu_s": row["cpu_s"], "first_tour_wall_s": trace[0][0] if trace else None,
            "first_final_cost_wall_s": trace[-1][0] if row["ok"] else None,
            "final_cost": cost, "bks": bks, "gap_pct": 100 * (cost - bks) / bks if row["ok"] else None,
            "native_first_final_trial": int(trial[1]) if trial else None,
            "native_first_final_search_user_s": float(trial[3]) if trial else None,
            **phase, "native_run_user_s": float(final_run[2]) if final_run else None,
        })
        for seconds, value in trace:
            traces.append({
                "instance": name, "n": n, "band": band, "seed": row["seed"],
                "wall_s": seconds, "cost": value, "bks": bks, "gap_pct": 100 * (value - bks) / bks,
            })
    return config["bands"], summary, traces


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def plot(path, bands, runs, traces):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, grid = plt.subplots(3, 2, figsize=(12, 9), layout="constrained")
    cumulative = [trace["wall_s"] for trace in traces]
    limits = (10 ** math.floor(math.log10(min(cumulative))),
              10 ** math.ceil(math.log10(max(r["solver_wall_s"] for r in runs))))
    for i, (band, ax) in enumerate(zip(bands, grid.flat), 1):
        for color, run in zip(("#086788", "#B25724"), [r for r in runs if r["band"] == i]):
            points = [r for r in traces if r["instance"] == run["instance"]]
            if not points:
                continue
            x, y = [r["wall_s"] for r in points], [r["gap_pct"] for r in points]
            label = f'{run["instance"]} ({run["n"]:,})'
            ax.step(x + [max(x[-1], run["solver_wall_s"])], y + [y[-1]],
                    where="post", color=color, label=label, linewidth=2)
            ax.scatter(x[-1], y[-1], color=color, s=20, zorder=3)
        ax.set(xscale="log", xlim=limits, ylim=(-0.0007, 10),
               xlabel="Wall time (s, log scale)", ylabel="Gap to BKS (%)",
               title=f'{band["min_n"]:,}–{band["max_n"]:,} nodes')
        ax.set_yscale("symlog", linthresh=0.01)
        ax.set_yticks([0, 0.01, 0.1, 1, 10], labels=["0", "0.01", "0.1", "1", "10"])
        ax.grid(alpha=0.2)
        ax.legend(loc="upper right", frameon=False)
    key = grid.flat[-1]
    key.set_axis_off()
    key.text(0.03, 0.75, "One fixed seed per instance\n"
             "Stairs show verified tour snapshots\n"
             "Dots mark the first observation of final quality\n"
             "Lines end at solver exit or the wall deadline",
             fontsize=12, va="top", linespacing=1.6)
    fig.suptitle("T10  |  Stock LKH-2.0.12 quality over time", fontsize=17, fontweight="bold")
    fig.savefig(path, dpi=160)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--plot", action="store_true")
    args = parser.parse_args()
    bands, summary, traces = summarize(args.root)
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / "baseline-summary.csv", summary)
    write_csv(args.output / "quality-traces.csv", traces)
    if args.plot:
        plot(args.output / "quality-curves.png", bands, summary, traces)


if __name__ == "__main__":
    main()
