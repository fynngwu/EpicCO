"""Install checksum-pinned TSPLIB development and operator-only test splits."""

import gzip
import hashlib
import json
import os
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from problems import tsp

ROOT = Path(os.environ.get("SE_ROOT", Path(__file__).resolve().parents[1]))
BASE = ROOT / "common/tsp-baseline"
URL = "https://comopt.ifi.uni-heidelberg.de/software/TSPLIB95/tsp/"


def checked_instance(row, destination):
    name = row["name"]
    path = destination / f"{name}.tsp"
    if path.is_file():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == row["sha256"]:
            return data
    with urllib.request.urlopen(f"{URL}{name}.tsp.gz", timeout=20) as response:
        data = gzip.decompress(response.read())
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ValueError(f"TSPLIB checksum mismatch: {name}")
    return data


def main():
    groups = json.loads((Path(__file__).resolve().parent / "tasks/tsp_lkh2_splits.json").read_text())
    assert len(groups) == 5
    names, hashes = set(), set()
    for group in groups:
        low, high = group["band"]
        for split in ("development", "test"):
            assert len(group[split]) == 2
            for row in group[split]:
                assert 100 <= low <= row["n"] <= high <= 1000
                assert row["name"] not in names and row["sha256"] not in hashes
                names.add(row["name"])
                hashes.add(row["sha256"])
    output = BASE / "t06"
    output.mkdir(parents=True, exist_ok=True)
    coordinates = set()
    for split in ("development", "test"):
        path = output / split
        path.mkdir(mode=0o700, exist_ok=True)
        path.chmod(0o700)
        instances = path / "instances"
        instances.mkdir(exist_ok=True)
        rows = [row for group in groups for row in group[split]]
        if set(p.stem for p in instances.glob("*.tsp")) - {r["name"] for r in rows}:
            raise ValueError(f"Unexpected instance in {split} directory")
        with ThreadPoolExecutor(max_workers=5) as workers:
            payloads = list(workers.map(lambda row: checked_instance(row, instances), rows))
        with tempfile.TemporaryDirectory(dir=path) as tmp:
            for row, payload in zip(rows, payloads):
                name = row["name"] + ".tsp"
                p = Path(tmp) / name
                p.write_bytes(payload)
                xy = tsp.parse(p)
                signature = tuple(sorted(xy.values()))
                if len(xy) != row["n"] or signature in coordinates:
                    raise ValueError(f"Incorrect size or duplicated coordinates: {row['name']}")
                coordinates.add(signature)
                os.replace(p, instances / name)
        (path / "bks.json").write_text(json.dumps({r["name"]: r["cost"] for r in rows}, indent=2) + "\n")
        print(f"{split}: {len(rows)} checksum-verified EUC_2D instances in five bands")
    test = output / "test"
    spec = {
        "problem": "tsp", "pool": os.environ.get("SE_POOL", str(ROOT / "pool")),
        "out": str(test / "results"),
        "arms": {"lkh2-stock": {"tree": str(BASE / "LKH-2.0.12")}},
        "suites": {"held-out": {"dir": str(test / "instances"), "bks": str(test / "bks.json"),
                               "seeds": [101, 102, 103]}},
    }
    (test / "final-spec.json").write_text(json.dumps(spec, indent=2) + "\n")


if __name__ == "__main__":
    main()
