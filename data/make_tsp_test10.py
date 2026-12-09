#!/usr/bin/env python3
"""Generate the independent 10-instance TSP test set (never shown to the optimizer).

The CVRP campaigns used two instances at each of n = 100, 200, 500, 800, 1000.
This set mirrors the dev schedule but uses fresh seeds with two spatial distributions per size
(uniform and clustered), generated from this repository's generator only --
no TSPLIB benchmark instance or reference tour is used.  The SHA256 manifest
freezes the set: every island must evaluate exactly these files.
"""
import hashlib
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_tsp  # noqa: E402

SIZES = [100, 200, 500, 800, 1000]
FAMILIES = ["uniform", "cluster"]
SEED = 30261210
OUT = HERE / "tsp" / "test10"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest, sums = [], []
    for size in SIZES:
        for fam in FAMILIES:
            idx = list(make_tsp.FAMILIES).index(fam)
            seed = SEED + size * 1000 + idx * 100
            rng = random.Random(seed)
            pts = make_tsp.dedupe(rng, make_tsp.FAMILIES[fam](rng, size))
            if len(pts) != size:
                raise SystemExit("generator returned %d points for n=%d" % (len(pts), size))
            name = "tsp_%s%d_T1" % (fam[0], size)
            path = OUT / (name + ".tsp")
            make_tsp.write_tsp(path, name, pts)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            manifest.append({"name": name, "n": size, "family": fam, "seed": seed, "sha256": digest})
            sums.append("%s  %s" % (digest, path.name))
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    (OUT / "bks.json").write_text(json.dumps({m["name"]: None for m in manifest}, indent=1))
    (OUT / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    print("wrote %d instances to %s" % (len(manifest), OUT))


if __name__ == "__main__":
    main()
