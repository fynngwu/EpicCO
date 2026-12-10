"""Use a separate gprof build of pristine LKH to inspect CPU hotspots."""

import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

root, repo = map(lambda argument: Path(argument).resolve(), sys.argv[1:])
sys.path.insert(0, str(repo / "framework"))

import poolclient
import tsp_protocol
from problems import tsp


def main():
    profiles = root / "profile"
    pool = profiles / "pool"
    runs_dir = profiles / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    config = json.loads((root / "config.json").read_text())
    rows = {row["name"]: row for band in config["bands"] for row in band["instances"]}
    names = config["gprof_instances"]
    seed = config["seed"]
    jobs, meta = [], []
    for name in sorted(names, key=lambda name: -rows[name]["n"]):
        instance = root / "instances" / f"{name}.tsp"
        tour = runs_dir / f"{name}.sol"
        log = runs_dir / f"{name}.log"
        budget = tsp.time_limit(rows[name]["n"])
        command = tsp.run_cmd(profiles / "bin", instance, tour, budget, seed)
        gmon_prefix = runs_dir / f"{name}.gmon"
        jobs.append({
            **tsp_protocol.job_options(command, tour, budget),
            "cwd": str(runs_dir), "stdout": str(log),
            "gpu": False, "env": {"GMON_OUT_PREFIX": str(gmon_prefix), "LC_ALL": "C"},
        })
        meta.append((name, instance, tour, budget))
    results = poolclient.run_jobs(pool, jobs, tag="t10-gprof")
    with (profiles / "results.jsonl").open("w") as stream:
        for (name, instance, tour, budget), worker in zip(meta, results):
            record = tsp_protocol.verified_result(tsp, instance, tour, {}, budget, worker)
            gmon = sorted(runs_dir.glob(f"{name}.gmon.*"))
            record.update({"name": name, "n": rows[name]["n"], "seed": seed,
                           "T": budget, "cpu_s": worker.get("cpu_s"), "core": worker["cpu"],
                           "gmon": [f.name for f in gmon]})
            stream.write(json.dumps(record) + "\n")
            if gmon:
                assert len(gmon) == 1, f"multiple raw profiles for {name}"
                with (profiles / f"{name}.gprof.txt").open("w") as output:
                    subprocess.run(["gprof", "-b", str(profiles / "bin/solver"), str(gmon[0])],
                                   stdout=output, check=True)
    (profiles / "COMPLETE").write_text(datetime.datetime.now().astimezone().isoformat() + "\n")


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    main()
