#!/usr/bin/env python3
"""Generate, screen and stage deterministic T17 EUC_2D instances."""

import argparse
import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
from pathlib import Path

from prepare_tsp_t12 import BASE, TASKS, freeze_tree, stock_src_sha256, write_json

FAMILIES = ("uniform", "clusters", "density", "grid", "strip")
SIZES = (1000, 2000, 4000, 6000, 8000)
MANIFEST = TASKS / "tsp_lkh2_t17.json"
OPTS = {"lkh_runs": 10000}


def instance(path, family, n, seed):
    rng = random.Random(seed)
    width = math.ceil(math.sqrt(n))
    cells = rng.sample(range(width * width), n) if family == "grid" else range(n)
    centers = [(rng.uniform(0.12, 0.88), rng.uniform(0.12, 0.88)) for _ in range(12)]
    points = []
    for i in cells:
        x, y = rng.random(), rng.random()
        if family == "clusters":
            cx, cy = rng.choice(centers)
            x, y = cx + rng.gauss(0, 0.035), cy + rng.gauss(0, 0.035)
        elif family == "density":
            x, y = x**2.5, y**1.5
        elif family == "grid":
            x, y = ((i % width + 0.15 + 0.7 * x) / width,
                    (i // width + 0.15 + 0.7 * y) / width)
        elif family == "strip":
            y = 0.04 * y + 0.02 * math.sin(2 * math.pi * x)
        points.append((round(x * 1_000_000), round(y * 1_000_000)))
    if len(set(points)) != n:
        raise ValueError(f"repeated coordinates for {path.stem}")
    data = (f"NAME: {path.stem}\nTYPE: TSP\nDIMENSION: {n}\nEDGE_WEIGHT_TYPE: EUC_2D\nNODE_COORD_SECTION\n"
            + "".join(f"{i} {x} {y}\n" for i, (x, y) in enumerate(points, 1)) + "EOF\n")
    path.write_text(data, encoding="ascii")
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def stock(tree, output):
    if not output.exists():
        output.mkdir()
        freeze_tree(tree, output)
    expected = json.loads((TASKS / "tsp_lkh2_t12.json").read_text())["stock_src_sha256"]
    if stock_src_sha256(output) != expected:
        raise ValueError("Stock source differs from the pinned LKH-2.0.12 release")


def evaluation(out, pool, suite, rows, budget, seeds, arms):
    instances = {
        "dir": str(out / "instances"), "wall_budget_s": budget, "seeds": seeds,
        "instance_hashes": {row["name"]: row["sha256"] for row in rows},
        "bks": str(out / "bks.json"),
    }
    write_json(out / "eval.json", {
        "problem": "tsp", "pool": str(pool), "out": str(out / "results"),
        "arms": {name: {"tree": str(tree), "opts": OPTS} for name, tree in arms.items()},
        "suites": {suite: instances}, "chunk": 5 if suite == "screen" else 256,
    })


def screen(out, tree, pool):
    stock(tree, out / "stock")
    rows = []
    for j, family in enumerate(FAMILIES):
        for n in SIZES:
            name = f"{family}-{n}"
            seed = 170000 + j
            digest = instance(out / "instances" / f"{name}.tsp", family, n, seed)
            rows.append(dict(name=name, family=family, n=n, seed=seed, sha256=digest))
    write_json(out / "grid.json", rows)
    write_json(out / "bks.json", {row["name"]: None for row in rows})
    evaluation(out, pool, "screen", rows, 30, [70001], {"v0": out / "stock"})


def screen_rows(out):
    runs = [json.loads(line) for line in (out / "results/results.jsonl").read_text().splitlines()]
    rows = {row["name"]: row for row in json.loads((out / "grid.json").read_text())}
    for run in runs:
        row = rows[run["name"]]
        trace = run["trace"]
        log = out / "results/runs" / f"v0__screen__{row['name']}__s{run['seed']}.log"
        match = re.search(r"Preprocessing time = ([0-9.]+)", log.read_text(errors="replace"))
        yield {**row, "generation_seed": row["seed"], "preprocessing_s": float(match[1]) if match else None,
               "first_s": trace[0][0] if trace else None, **run}


def select(out):
    runs = list(screen_rows(out))
    write_json(out / "screen.json", runs)
    if len(runs) != len(FAMILIES) * len(SIZES):
        raise ValueError("Complete the 25-instance screen before freezing the split")
    policy = json.loads(MANIFEST.read_text())
    policy["splits"] = {"development": [], "test": []}
    for j, family in enumerate(FAMILIES):
        viable = [r for r in runs if r["family"] == family and r["ok"]]
        if not viable:
            raise ValueError(f"No valid tours for {family}")
        def rank(row):
            first, last = row["first_s"], row["trace"][-1][0]
            prep = row["preprocessing_s"]
            return (prep is not None and prep <= 10 and first <= 15,
                    len(row["trace"]) > 1 and last >= 15, prep is not None and prep <= 10, row["n"])
        row = max(viable, key=rank)
        keys = ("name", "family", "n", "sha256")
        dev = {key: row[key] for key in keys}
        dev["seed"] = row["generation_seed"]
        policy["splits"]["development"].append({**dev, "reference": row["cost"]})
        test = {**dev, "name": "test-" + dev["name"], "seed": 171000 + j}
        test["sha256"] = instance(out / "instances" / (test["name"] + ".tsp"),
                                  family, test["n"], test["seed"])
        policy["splits"]["test"].append(test)
    write_json(out / "manifest.json", policy)


def stage(out, tree, pool, manifest, split, candidate):
    policy = json.loads(manifest.read_text())
    rows = policy["splits"][split]
    if len(rows) != len(FAMILIES) or {row["family"] for row in rows} != set(FAMILIES):
        raise ValueError(f"Expected one instance per family in {split}")
    stock(tree, out / "stock")
    for row in rows:
        digest = instance(out / "instances" / (row["name"] + ".tsp"), row["family"], row["n"], row["seed"])
        if digest != row["sha256"]:
            raise ValueError(f"Instance checksum mismatch: {row['name']}")
    budget = policy["wall_budget_s"]
    write_json(out / "bks.json", {row["name"]: row.get("reference") for row in rows})
    if split == "test":
        arms = {"v0": out / "stock"}
        if candidate:
            freeze_tree(candidate, out / "candidate", include_cuda=True)
            arms["candidate"] = out / "candidate"
        evaluation(out, pool, split, rows, budget, policy["test_seeds"], arms)
        return
    task = json.loads((TASKS / "tsp_lkh2_formal.json").read_text())
    task.update(research_profile="t17", dataset=policy["id"], upstream=str(out / "stock"),
                train_dir=str(out / "instances"), bks=str(out / "bks.json"),
                train_opts=OPTS, wall_budget_s=budget, session_cap_s=7200,
                v4=policy["judge"], t17_islands=policy["islands"])
    task["prompt"].update(
        protocol_text=f"The budget per solve is {budget} wall seconds including preprocessing and GPU startup. "
                      "Reference costs are observed stock LKH results.",
        baseline_text="The stock tree uses native multi-run LKH with shared preprocessing.",
        selection_text="Judge compares paired final costs and independently clocked times to the same cost. "
                       "A speed pass preserves every paired final cost.",
    )
    write_json(out / "task.json", task)


def campaigns(task_path, group, root, gpu_slots, gpu_mps, cpu_slots):
    task = json.loads(task_path.read_text())
    policies = task["t17_islands"]
    names = {label: f"{group}_{label}" for label in policies}
    setup = Path(__file__).with_name("setup_camp.py")
    for label, policy in policies.items():
        name = names[label]
        config = root / "camp" / name / "camp.json"
        pool = str(root / "pools" / name)
        resources = {"gpu_slots": int(gpu_slots), "gpu_mps": gpu_mps == "1", "cpu_slots": cpu_slots}
        if config.is_file():
            current = json.loads(config.read_text())
            expected = {"research_profile": "t17", "pool": pool, **resources}
            if any(current.get(key) != value for key, value in expected.items()):
                raise ValueError(f"Resume {name} with its original resource configuration or use a new campaign name")
            continue
        scout = label != "G"
        offset = policy["seed_offset"]
        seeds = [offset + i for i in range(1, task["v4"]["max_seeds"] + 1)]
        coordination = (
            "Declare each new direction with `python3 tools/ctl.py claim \"<one sentence>\"`. "
            "Use the shared briefs to avoid overlapping work. All three islands can change CPU/GPU "
            "cooperation, algorithm structure or execution efficiency. "
        ) + ("Your accepted changes are offered to the lead. At session boundaries follow its version."
             if scout else "Review scout offers in offers/INDEX.md. Declare offers with "
             "`claim \"offer S1_v1: ...\"` and retest on this island before accepting.")
        opts = dict(group=group, role=policy["role"], sync_main=scout,
                    peers=[other for other in names.values() if other != name], island_text=coordination,
                    v4={**task["v4"], "seed_offset": offset, "base_seeds": seeds},
                    seeds=seeds, calibration_seeds=seeds[:len(task["v4"]["cand_seeds"])], **resources)
        subprocess.run([sys.executable, str(setup), name, str(task_path), "--no-fresh",
                        *(f"{key}={json.dumps(value)}" for key, value in opts.items())],
                       env=dict(os.environ, SE_POOL=pool), check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("screen", "select", "development", "test"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--stock-tree", type=Path, default=BASE / "LKH-2.0.12")
    parser.add_argument("--pool", type=Path)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    if args.mode == "select":
        select(out)
        return
    (out / "instances").mkdir(parents=True, mode=0o700, exist_ok=False)
    pool = (args.pool or out / "pool").resolve()
    if args.mode == "screen":
        screen(out, args.stock_tree, pool)
    else:
        stage(out, args.stock_tree, pool, args.manifest, args.mode, args.candidate)


if __name__ == "__main__":
    main()
