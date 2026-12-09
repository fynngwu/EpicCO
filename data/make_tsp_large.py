#!/usr/bin/env python3
"""Generate a held-out large-scale TSP set (n = 2000, 5000, 10000).

Used only after the research phase, for scaling checks; never shown to the
optimizer.  The generator is the same as for dev10/test10, with fresh seeds.
"""
import hashlib
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_tsp  # noqa: E402

SIZES = [2000, 5000, 10000]
FAMILIES = ["uniform", "cluster"]
SEED = 40261210
OUT = HERE / "tsp" / "large6"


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
            name = "tsp_%s%d_L1" % (fam[0], size)
            path = OUT / (name + ".tsp")
            make_tsp.write_tsp(path, name, pts)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            manifest.append({"name": name, "n": size, "family": fam, "seed": seed, "sha256": digest})
            sums.append("%s  %s" % (digest, path.name))
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    (OUT / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    print("wrote %d instances to %s" % (len(manifest), OUT))


if __name__ == "__main__":
    main()
