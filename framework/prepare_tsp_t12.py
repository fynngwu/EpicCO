#!/usr/bin/env python3
"""Stage one checksum-pinned T12 split and write its EpicCO configuration."""

import argparse
import gzip
import hashlib
import io
import json
import os
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from problems import tsp

TASKS = Path(__file__).resolve().parent / "tasks"
BASE = TASKS.parents[1] / "common/tsp-baseline"


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def freeze_tree(tree, target, include_cuda=False):
    for sub in ("SRC", "CUDA") if include_cuda else ("SRC",):
        if (tree / sub).is_dir():
            shutil.copytree(tree / sub, target / sub, ignore=shutil.ignore_patterns("OBJ", "*.o"))
    if (tree / "README.txt").is_file():
        shutil.copy2(tree / "README.txt", target)


def stock_src_sha256(tree):
    files = sorted(p for p in (tree / "SRC").rglob("*") if p.is_file())
    checksums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(tree).as_posix()}\n"
                        for p in files)
    return hashlib.sha256(checksums.encode()).hexdigest()


def stage_instances(stage, rows, local, tsplib):
    stage.mkdir()
    archive = None
    for row in rows:
        name = row["name"]
        path = stage / f"{name}.tsp"
        if local:
            data = (local / path.name).read_bytes()
        elif "url" in row:
            data = fetch(row["url"])
        else:
            if archive is None:
                archive = fetch(tsplib["url"])
                if hashlib.sha256(archive).hexdigest() != tsplib["sha256"]:
                    raise ValueError("TSPLIB archive checksum mismatch")
            with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
                data = gzip.decompress(bundle.extractfile(row["member"]).read())
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError(f"Instance checksum mismatch: {name}")
        path.write_bytes(data)
        if tsp.size(path) != row["n"]:
            raise ValueError(f"Instance dimension mismatch: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("development", "final"))
    parser.add_argument("--profile", choices=("t12", "t14"), default="t12",
                        help="T14 starts from native multi-run LKH and enables development diagnostics")
    parser.add_argument("--instances", type=Path, help="Reuse original .tsp files from T11")
    parser.add_argument("--output", type=Path, help="New directory for the selected split")
    parser.add_argument("--stock-tree", type=Path, default=BASE / "LKH-2.0.12")
    parser.add_argument("--pool", type=Path, help="Pool directory for the evaluation spec")
    parser.add_argument("--candidate", type=Path, help="Frozen Judge version's src directory")
    args = parser.parse_args()
    final = args.mode == "final"
    t14 = args.profile == "t14"
    if final and (args.output is None or args.candidate is None):
        parser.error("final requires --output and --candidate")
    if not final and args.candidate is not None:
        parser.error("--candidate is for final evaluation")
    for tree in (args.stock_tree, args.candidate) if final else (args.stock_tree,):
        if not (tree / "SRC/Makefile").is_file():
            parser.error(f"No LKH SRC/Makefile in {tree}")
    if list(args.stock_tree.glob("CUDA/*.cu")):
        parser.error("--stock-tree must be the original CPU-only LKH-2.0.12 release")

    split = "test" if final else "development"
    output = (args.output or BASE / args.profile / "development").resolve()
    if output.exists():
        parser.error(f"Output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    default_pool = output / "pool" if final else Path(os.environ.get("SE_POOL", output / "pool"))
    pool = (args.pool or default_pool).resolve()
    stock = output / "stock"
    manifest = json.loads((TASKS / "tsp_lkh2_t12.json").read_text())
    rows = manifest["splits"][split]
    multi_opts = manifest["baseline_opts"]["lkh2-multi"]
    suite = {
        "dir": str(output / "instances"),
        "bks": str(output / "bks.json"),
        "instance_hashes": {row["name"]: row["sha256"] for row in rows},
        "wall_budget_s": manifest["wall_budget_s"],
        "seeds": manifest["seeds"][split],
    }
    spec = {
        "problem": "tsp",
        "pool": str(pool),
        "out": str(output / "results"),
        "arms": {name: {"tree": str(stock), "opts": opts}
                 for name, opts in manifest["baseline_opts"].items()},
        "suites": {"held-out" if final else split: suite},
    }

    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".t12-") as tmp:
        stage = Path(tmp) / "split"
        stage.mkdir(mode=0o700)
        freeze_tree(args.stock_tree, stage / "stock")
        if stock_src_sha256(stage / "stock") != manifest["stock_src_sha256"]:
            parser.error("Stock LKH source differs from the pinned T11 release.")
        stage_instances(stage / "instances", rows, args.instances, manifest["tsplib_archive"])
        write_json(stage / "bks.json", {row["name"]: row["bks"] for row in rows})
        if final:
            freeze_tree(args.candidate, stage / "candidate", include_cuda=True)
            spec["arms"]["candidate"] = {"tree": str(output / "candidate")}
            if t14:
                spec["arms"]["candidate"]["opts"] = multi_opts
            spec["exclusive_pool"] = True
            write_json(stage / "final-spec.json", spec)
        else:
            task = json.loads((TASKS / "tsp_lkh2_formal.json").read_text())
            task.update(dataset=manifest["id"], upstream=str(stock), train_dir=suite["dir"], bks=suite["bks"],
                        seeds=suite["seeds"], calibration_seeds=suite["seeds"],
                        wall_budget_s=suite["wall_budget_s"], long_factor=1.0)
            task["prompt"]["protocol_text"] = (
                f"Use the development suite for feedback. Each run has {suite['wall_budget_s']} seconds "
                "of end-to-end wall time, including solver and GPU startup, transfers and computation. "
                "Builds and queue wait are outside that budget. Keep held-out evaluation for the frozen solver."
            )
            if t14:
                task.update(research_profile="t14", train_opts=multi_opts, diagnostics={
                    "quick": {"instance": "d2103", "budget_s": 30},
                    "search": {"instance": "rl5934", "budget_s": 90},
                    "large": {"instance": "usa13509", "budget_s": 240},
                })
            write_json(stage / "task.json", task)
            write_json(stage / "baseline-spec.json", spec)
        stage.rename(output)
    print(f"{manifest['id']} {split}: {len(rows)} verified EUC_2D instances in {output}")


if __name__ == "__main__":
    main()
