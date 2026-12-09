#!/usr/bin/env python3
"""Generate independent symmetric Euclidean TSP instances (TSPLIB EUC_2D).

No TSPLIB test instance and no reference tour is used: every instance comes from
this generator and its seed is recorded in the manifest.  Distances follow the
TSPLIB EUC_2D rule: nint(sqrt(dx*dx + dy*dy)).

  python3 data/make_tsp.py --out data/tsp/train --seed 20261208 \
      --sizes 50 100 200 500 1000 2000 --families uniform cluster grid mixed
"""
import argparse
import json
import math
import random
from pathlib import Path


def uniform(rng, n):
    return [(rng.randrange(0, 1001), rng.randrange(0, 1001)) for _ in range(n)]


def clustered(rng, n):
    c = max(4, min(16, n // 25))
    cx = [(rng.randrange(80, 921), rng.randrange(80, 921)) for _ in range(c)]
    sigma = 55.0
    pts = []
    while len(pts) < n:
        x0, y0 = rng.choice(cx)
        x = int(round(rng.gauss(x0, sigma)))
        y = int(round(rng.gauss(y0, sigma)))
        pts.append((min(1000, max(0, x)), min(1000, max(0, y))))
    return pts


def grid(rng, n):
    k = max(2, int(math.ceil(math.sqrt(n))))
    step = 1000.0 / (k + 1)
    pts = []
    for i in range(k):
        for j in range(k):
            if len(pts) >= n:
                break
            jitter = 0.22 * step
            x = int(round(step * (i + 1) + rng.uniform(-jitter, jitter)))
            y = int(round(step * (j + 1) + rng.uniform(-jitter, jitter)))
            pts.append((min(1000, max(0, x)), min(1000, max(0, y))))
    while len(pts) < n:  # k*k may be < n for the last cell only when n is not a square
        pts.append((rng.randrange(0, 1001), rng.randrange(0, 1001)))
    rng.shuffle(pts)
    return pts[:n]


def mixed(rng, n):
    a, b = n // 3, n // 3
    pts = uniform(rng, n - a - b)
    pts += clustered(rng, a)
    pts += grid(rng, b)
    rng.shuffle(pts)
    return pts



def multiscale(rng, n):
    """Hierarchical clusters: a few super-clusters, each with several tight sub-clusters.

    The varying density and scale create local optima at more than one length scale, which a
    single-scale clustered instance does not.  Parameters are fixed per instance (not selected
    by LKH performance)."""
    S = rng.choice((3, 4, 5))
    supers = [(rng.uniform(120, 880), rng.uniform(120, 880)) for _ in range(S)]
    subs = []
    for sx, sy in supers:
        C = rng.randint(4, 8)
        spread = rng.uniform(45, 95)
        for _ in range(C):
            cx = min(980, max(20, rng.gauss(sx, spread)))
            cy = min(980, max(20, rng.gauss(sy, spread)))
            sigma = rng.uniform(5.0, 22.0)
            subs.append((cx, cy, sigma))
    pts = []
    while len(pts) < n:
        cx, cy, sigma = rng.choice(subs)
        x = int(round(rng.gauss(cx, sigma)))
        y = int(round(rng.gauss(cy, sigma)))
        pts.append((min(1000, max(0, x)), min(1000, max(0, y))))
    return pts


def anisotropic(rng, n):
    """Elongated, rotated clusters: direction-dependent distance structure."""
    C = max(4, min(12, n // 60))
    centers = [(rng.uniform(80, 920), rng.uniform(80, 920)) for _ in range(C)]
    clusters = []
    for cx, cy in centers:
        theta = rng.uniform(0.0, math.pi)
        aspect = rng.uniform(3.0, 8.0)
        sigma = rng.uniform(8.0, 28.0)
        clusters.append((cx, cy, theta, aspect, sigma))
    pts = []
    while len(pts) < n:
        cx, cy, theta, aspect, sigma = rng.choice(clusters)
        u = rng.gauss(0.0, sigma * aspect)
        v = rng.gauss(0.0, sigma)
        x = int(round(cx + u * math.cos(theta) - v * math.sin(theta)))
        y = int(round(cy + u * math.sin(theta) + v * math.cos(theta)))
        pts.append((min(1000, max(0, x)), min(1000, max(0, y))))
    return pts


def multiblob(rng, n):
    """A few well-separated dense blobs: a global routing choice plus local clusters."""
    B = rng.choice((3, 4, 5))
    centers = []
    for i in range(B):
        ang = 2.0 * math.pi * i / B + rng.uniform(-0.25, 0.25)
        rad = rng.uniform(0.30, 0.42) * 1000.0
        centers.append((500.0 + rad * math.cos(ang), 500.0 + rad * math.sin(ang)))
    pts = []
    while len(pts) < n:
        cx, cy = rng.choice(centers)
        sigma = rng.uniform(8.0, 26.0)
        x = int(round(rng.gauss(cx, sigma)))
        y = int(round(rng.gauss(cy, sigma)))
        pts.append((min(1000, max(0, x)), min(1000, max(0, y))))
    return pts


FAMILIES = {"uniform": uniform, "cluster": clustered, "grid": grid, "mixed": mixed,
            "multiscale": multiscale, "aniso": anisotropic, "multiblob": multiblob}


def dedupe(rng, pts):
    seen, out = set(), []
    for x, y in pts:
        while (x, y) in seen:
            x = min(1000, max(0, x + rng.choice((-1, 1))))
            y = min(1000, max(0, y + rng.choice((-1, 1))))
        seen.add((x, y))
        out.append((x, y))
    return out


def write_tsp(path, name, pts):
    lines = ["NAME : %s" % name, "COMMENT : generated, no benchmark instance", "TYPE : TSP",
             "DIMENSION : %d" % len(pts), "EDGE_WEIGHT_TYPE : EUC_2D", "NODE_COORD_SECTION"]
    lines += ["%d %d %d" % (i + 1, x, y) for i, (x, y) in enumerate(pts)]
    lines.append("EOF")
    path.write_text("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20261208)
    ap.add_argument("--sizes", type=int, nargs="+", default=[50, 100, 200, 500, 1000, 2000])
    ap.add_argument("--families", nargs="+", default=["uniform", "cluster", "grid", "mixed"])
    ap.add_argument("--reps", type=int, default=1, help="instances per (size, family)")
    ap.add_argument("--prefix", default="tsp")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for size in args.sizes:
        for fam in args.families:
            for rep in range(args.reps):
                seed = args.seed + size * 1000 + list(FAMILIES).index(fam) * 100 + rep
                rng = random.Random(seed)
                pts = dedupe(rng, FAMILIES[fam](rng, size))
                if len(pts) != size:
                    raise SystemExit("generator returned %d points for n=%d" % (len(pts), size))
                name = "%s_%s%d_%02d" % (args.prefix, fam[0], size, rep)
                write_tsp(out / (name + ".tsp"), name, pts)
                manifest.append({"name": name, "n": size, "family": fam, "seed": seed})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    (out / "bks.json").write_text(json.dumps({m["name"]: None for m in manifest}, indent=1))
    print("wrote %d instances to %s" % (len(manifest), out))


if __name__ == "__main__":
    main()
