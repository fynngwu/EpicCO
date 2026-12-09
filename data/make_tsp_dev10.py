#!/usr/bin/env python3
"""Generate the frozen 10-instance hard TSP development set.

Five sizes (100, 200, 500, 800, 1000) x two instances: one uniform and one structured.
The structured family differs by size (multiscale, anisotropic, multiblob) so the set
covers several representative hard geometries without selecting instances by LKH or
GPU performance.  The old uniform+cluster set is kept as data/tsp/regress10 for
historical/regression comparison.

The SHA256 manifest freezes the set: every island must evaluate exactly these files.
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
STRUCT = {100: "multiscale", 200: "aniso", 500: "multiblob", 800: "multiscale", 1000: "aniso"}
SEED = 20261211
OUT = HERE / "tsp" / "dev10"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest, sums = [], []
    for size in SIZES:
        for kind, fam in (("u", "uniform"), ("s", STRUCT[size])):
            idx = list(make_tsp.FAMILIES).index(fam)
            seed = SEED + size * 1000 + idx * 100 + (0 if kind == "u" else 1)
            rng = random.Random(seed)
            pts = make_tsp.dedupe(rng, make_tsp.FAMILIES[fam](rng, size))
            if len(pts) != size:
                raise SystemExit("generator returned %d points for n=%d" % (len(pts), size))
            name = "tsp_%s%d_00" % (kind, size)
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
