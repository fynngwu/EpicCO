#!/usr/bin/env python3
"""Generate the independent 10-instance TSP test set (never shown to the optimizer).

Same five sizes and structured-family schedule as the dev set, with fresh seeds.
The SHA256 manifest freezes the set; only the finalizer uses it.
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
SEED = 30261211
OUT = HERE / "tsp" / "test10"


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
            name = "tsp_%s%d_T1" % (kind, size)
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
