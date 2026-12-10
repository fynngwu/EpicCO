"""Prepare and screen the official TSPLIB archive with the existing EpicCO Pool."""

import argparse
import gzip
import hashlib
import json
import math
import re
import sys
import tarfile
from pathlib import Path

SECONDS = 600
SEEDS = (1, 2, 3)
TSPLIB = "https://comopt.ifi.uni-heidelberg.de/software/TSPLIB95/tsp/"
ARCHIVE_SHA = "0b0b9a2958ea0ac7c854bf2589b37b76b38b27bca04815d86489e4d76fa3ac61"
BINARY_SHA = "85482d49238d0552e7ff358e3dac24c20e5d4169585a0291b0005fe544f9fac6"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_text())


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


def results(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def signals(row):
    if not row["ok"]:
        return False, False, False
    assert row["trace"][-1][1] == row["cost"]
    return (row["elapsed"] > 60, row["trace"][-1][0] > 30,
            row["cost"] > row["reference_cost"])


def prepare(root, t10, tsp):
    archive = root / "source/ALL_tsp.tar.gz"
    reference = root / "source/TSP-BEST.html"
    assert sha(archive.read_bytes()) == ARCHIVE_SHA
    reference_text = re.sub(r"<[^>]*>", " ", reference.read_text())
    best = {name: int(cost) for name, cost in re.findall(
        r"\b([A-Za-z][A-Za-z0-9]*\d)\s*:\s*(\d+)", reference_text)}
    inventory = []
    with tarfile.open(archive) as bundle:
        for member in bundle:
            if not member.isfile() or not member.name.endswith(".tsp.gz"):
                continue
            payload = gzip.decompress(bundle.extractfile(member).read())
            fields = dict(re.findall(rb"^\s*(NAME|TYPE|DIMENSION|EDGE_WEIGHT_TYPE)\s*:\s*([^\r\n]+)",
                                     payload, re.M | re.I))
            fields = {k.decode().upper(): v.decode().strip() for k, v in fields.items()}
            name = Path(member.name).name.removesuffix(".tsp.gz")
            n = int(fields["DIMENSION"])
            eligible = fields["TYPE"] == "TSP" and fields["EDGE_WEIGHT_TYPE"] == "EUC_2D" and 1000 <= n <= 20000
            row = {"name": name, "member": member.name, "n": n, "type": fields["TYPE"],
                   "edge_weight_type": fields["EDGE_WEIGHT_TYPE"], "sha256": sha(payload),
                   "eligible": eligible}
            if eligible:
                path = root / "instances" / f"{name}.tsp"
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(payload)
                assert tsp.size(path) == n, name
                row["bks"] = best[name]
            inventory.append(row)
    assert len(inventory) == len({row["name"] for row in inventory})
    eligible = {row["name"]: row for row in inventory if row["eligible"]}
    solver, = (t10 / "baseline/bin").glob("lkh2-stock_*/solver")
    assert sha(solver.read_bytes()) == BINARY_SHA and not (solver.parent / ".cuda").exists()
    old_config = load(t10 / "config.json")
    original = {row["name"]: row for band in old_config["bands"] for row in band["instances"]}
    reused = results(t10 / "baseline/results.jsonl")
    assert len(reused) == len(original) == len({row["name"] for row in reused})
    for row in reused:
        name = row["name"]
        assert all(original[name][key] == eligible[name][key] for key in ("sha256", "bks", "n")), name
        clocks, = (t10 / "baseline/runs").glob(f"*__{name}__s1.sol.wall.json")
        wall = load(clocks)
        assert (row["ok"] and not row["deadline_hit"] and not row["multi_core"] and row["gpu"] is None
                and wall["rc"] == 0 and row["seed"] == SEEDS[0] and row["protocol"] == "tsp-wall-v1"
                and wall["elapsed"] == row["elapsed"] < min(SECONDS, row["T"])
                and row["reference_cost"] == eligible[name]["bks"]), name
    dump(root / "inventory.json", sorted(inventory, key=lambda row: (row["n"], row["name"])))
    dump(root / "bks.json", {name: row["bks"] for name, row in sorted(eligible.items())})
    dump(root / "provenance.json", {
        "archive": TSPLIB + archive.name, "archive_sha256": ARCHIVE_SHA,
        "reference": TSPLIB + reference.name, "reference_sha256": sha(reference.read_bytes()),
        "index": TSPLIB + "tspindex.html", "index_sha256": sha((root / "source/tspindex.html").read_bytes()),
        "stock_release_sha256": old_config["stock_sha256"], "stock_binary_sha256": BINARY_SHA,
        "t10_results_sha256": sha((t10 / "baseline/results.jsonl").read_bytes()),
        "wall_budget_s": SECONDS, "seeds": SEEDS, "cpu_slots": 6,
    })
    return eligible, solver, reused


def write_spec(root, stage, solver, instances, selected, seeds, tsp):
    suites = {}
    for name in sorted(selected, key=lambda name: (-instances[name]["n"], name)):
        native = tsp.time_limit(instances[name]["n"])
        scale = SECONDS / native
        if native * scale > SECONDS:
            scale = math.nextafter(scale, 0.0)
        assert 0 <= SECONDS - native * scale < 1e-9
        suites[name] = {"dir": str(root / "instances"), "bks": str(root / "bks.json"),
                        "only": [name], "seeds": list(seeds), "time_scale": scale}
    dump(root / stage / "spec.json", {
        "problem": "tsp", "pool": str(root / "pool"), "out": str(root / stage),
        "arms": {"lkh2-stock": {"bindir": str(solver.parent)}},
        "suites": suites, "tag": "t11-" + stage, "chunk": max(1, len(suites) * len(seeds)),
    })
    print(f"{stage}: {len(suites)} instances × {len(seeds)} seeds", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("repo", type=Path)
    parser.add_argument("stage", choices=("prepare", "validation"))
    args = parser.parse_args()
    root, repo = args.root.resolve(), args.repo.resolve()
    t10 = root.parent / "t10-stock"
    sys.path.insert(0, str(repo / "framework"))
    from problems import tsp

    if args.stage == "prepare":
        eligible, solver, reused = prepare(root, t10, tsp)
        fresh = eligible.keys() - {row["name"] for row in reused}
        write_spec(root, "screening", solver, eligible, fresh, SEEDS[:1], tsp)
        candidates = [row["name"] for row in reused if any(signals(row))]
        write_spec(root, "validation-t10", solver, eligible, candidates, SEEDS[1:], tsp)
    else:
        eligible = {r["name"]: r for r in load(root / "inventory.json") if r["eligible"]}
        solver, = (t10 / "baseline/bin").glob("lkh2-stock_*/solver")
        rows = results(root / "screening/results.jsonl")
        spec = load(root / "screening/spec.json")
        assert len(rows) == len(spec["suites"]) == len({row["name"] for row in rows})
        assert {row["name"] for row in rows} == spec["suites"].keys()
        candidates = [row["name"] for row in rows if any(signals(row))]
        write_spec(root, "validation", solver, eligible, candidates, SEEDS[1:], tsp)


if __name__ == "__main__":
    main()
