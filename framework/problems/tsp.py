"""TSP plugin for EpicCO: TSPLIB EUC_2D parsing, independent tour checking, build and run commands.

The solver is one process: one CPU core drives one GPU.  The verification here never trusts the
solver's own cost: it re-reads the tour, checks the permutation and recomputes every distance.
"""
import math
import os
import re

NAME = "tsp"
OBJECTIVE = "min"
INSTANCE_GLOB = "*.tsp"
ALLOW_GPU = True
# Every TSP run must write a valid best-so-far progress curve.  The LKH adapter streams it from
# LKH's TOUR_FILE, the CUDA solver writes it every 0.25 s, and the baselines use the same executor;
# without it a run cannot be used for time-to-target or accepted by the gate.
PROGRESS_REQUIRED = True


def parse(path):
    hdr, xy, sec, edge = {}, {}, None, []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            u = s.upper()
            if u.startswith("EOF"):
                if sec == "edge":
                    return _parse_full(path, hdr, edge)
                break
            if u.startswith("NODE_COORD_SECTION"):
                sec = "xy"
                continue
            if u.startswith("EDGE_WEIGHT_SECTION"):
                sec = "edge"
                continue
            if sec is None:
                if ":" in s:
                    k, v = s.split(":", 1)
                    hdr[k.strip().upper()] = v.strip()
                continue
            if sec == "xy":
                p = s.split()
                if len(p) >= 3:
                    xy[int(p[0])] = (float(p[1]), float(p[2]))
                elif len(p) == 1 and p[0] in ("-1", "EOF"):
                    sec = None
            elif sec == "edge":
                if s == "-1":
                    return _parse_full(path, hdr, edge)
                edge.extend(float(x) for x in s.split())
    if sec == "edge" and edge:
        return _parse_full(path, hdr, edge)
    dim = int(hdr["DIMENSION"])
    ewt = hdr.get("EDGE_WEIGHT_TYPE", "EUC_2D").upper()
    if ewt not in ("EUC_2D", "CEIL_2D"):
        raise ValueError("unsupported EDGE_WEIGHT_TYPE %s" % ewt)
    if len(xy) != dim:
        raise ValueError("coordinate count %d != DIMENSION %d" % (len(xy), dim))
    return {"n": dim, "xy": xy, "ewt": ewt, "hdr": hdr}


def _parse_full(path, hdr, vals):
    dim = int(hdr["DIMENSION"])
    ewt = hdr.get("EDGE_WEIGHT_TYPE", "EXPLICIT").upper()
    if ewt != "EXPLICIT":
        raise ValueError("EDGE_WEIGHT_SECTION with EDGE_WEIGHT_TYPE %s" % ewt)
    if len(vals) < dim * dim:
        raise ValueError("short EDGE_WEIGHT_SECTION")
    return {"n": dim, "matrix": vals[:dim * dim], "ewt": "EXPLICIT", "hdr": hdr}


def size(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.upper().startswith("DIMENSION"):
                return int(line.split(":")[1])
    raise ValueError("no DIMENSION")


def _dist(I, a, b):
    if I["ewt"] == "EXPLICIT":
        return int(round(I["matrix"][(a - 1) * I["n"] + (b - 1)]))
    x1, y1 = I["xy"][a]
    x2, y2 = I["xy"][b]
    d = math.hypot(x1 - x2, y1 - y2)
    return int(math.floor(d + 0.5)) if I["ewt"] == "EUC_2D" else int(math.ceil(d - 1e-12))


def verify(inst_path, sol_path, opts=None):
    """Recompute a tour's cost. Returns {"ok", "cost", "msg", "tour"}."""
    try:
        I = parse(inst_path)
    except Exception as ex:
        return {"ok": False, "cost": None, "msg": "instance: %r" % (ex,)}
    if not os.path.exists(sol_path):
        return {"ok": False, "cost": None, "msg": "no solution file"}
    nums = []
    with open(sol_path, encoding="utf-8", errors="ignore") as f:
        sec = False
        for line in f:
            s = line.strip()
            if not s:
                continue
            if s.upper().startswith("TOUR_SECTION"):
                sec = True
                continue
            if not sec:
                m = re.match(r"(?:Tour|TOUR)\s*:\s*(.*)$", s, flags=re.I)
                if m:
                    nums.extend(int(x) for x in m.group(1).split())
                continue
            if s in ("-1", "EOF"):
                break
            nums.extend(int(x) for x in s.split())
    if not nums:
        return {"ok": False, "cost": None, "msg": "no tour"}
    n = I["n"]
    if len(nums) != n:
        return {"ok": False, "cost": None, "msg": "%d cities in tour, expected %d" % (len(nums), n)}
    seen = set()
    for c in nums:
        if c < 1 or c > n:
            return {"ok": False, "cost": None, "msg": "city %d out of range" % c}
        if c in seen:
            return {"ok": False, "cost": None, "msg": "city %d visited twice" % c}
        seen.add(c)
    if len(seen) != n:
        return {"ok": False, "cost": None, "msg": "%d cities missing" % (n - len(seen))}
    total = sum(_dist(I, nums[i], nums[(i + 1) % n]) for i in range(n))
    return {"ok": True, "cost": int(total), "msg": "", "tour": nums}


def validate_instance(path, lo, hi):
    try:
        I = parse(path)
    except Exception as ex:
        return False, "parse: %r" % (ex,)
    n = I["n"]
    if n < lo or n > hi:
        return False, "n=%d outside [%d, %d]" % (n, lo, hi)
    if I["ewt"] not in ("EUC_2D", "CEIL_2D", "EXPLICIT"):
        return False, "unsupported edge weights"
    pts = set()
    if I["ewt"] != "EXPLICIT":
        for i in range(1, n + 1):
            x, y = I["xy"][i]
            if not (math.isfinite(x) and math.isfinite(y)):
                return False, "non-finite coordinate"
            pts.add((x, y))
        if len(pts) < max(3, (n + 1) // 2):
            return False, "too many coincident points"
    return True, ""


def features(path):
    I = parse(path)
    n = I["n"]
    if I["ewt"] == "EXPLICIT":
        return {"n": n, "ewt": "EXPLICIT"}
    pts = [I["xy"][i] for i in range(1, n + 1)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return {"n": n, "x_range": [round(min(xs), 2), round(max(xs), 2)],
            "y_range": [round(min(ys), 2), round(max(ys), 2)], "ewt": I["ewt"]}


RANGE_FEATURES = []
RANGE_UPPER = ["x_range", "y_range"]


def canonical(path_in, path_out, rng=None):
    I = parse(path_in)
    n = I["n"]
    pts = [I["xy"][i] for i in range(1, n + 1)]
    if rng is not None:
        M = max(max(p) for p in pts)
        k = rng.randrange(8)

        def tr(p):
            x, y = p
            if k & 1:
                x = M - x
            if k & 2:
                y = M - y
            if k & 4:
                x, y = y, x
            return (x, y)

        pts = [tr(p) for p in pts]
        order = list(range(n))
        rng.shuffle(order)
        pts = [pts[i] for i in order]
    L = ["NAME : instance", "COMMENT : none", "TYPE : TSP", "DIMENSION : %d" % n,
         "EDGE_WEIGHT_TYPE : EUC_2D", "NODE_COORD_SECTION"]
    L += ["%d %s %s" % (i + 1, _fmt(p[0]), _fmt(p[1])) for i, p in enumerate(pts)]
    L.append("EOF")
    with open(path_out, "w") as f:
        f.write("\n".join(L) + "\n")


def _fmt(v):
    return str(int(v)) if v == int(v) else repr(v)


def signature(path):
    I = parse(path)
    n = I["n"]
    if I["ewt"] == "EXPLICIT":
        return (n, tuple(I["matrix"]))
    return (n, frozenset(I["xy"][i] for i in range(1, n + 1)))


def sig_similarity(a, b):
    if a[0] == b[0] and len(a) == 2 and len(b) == 2:
        try:
            return len(set(a[1]) & set(b[1])) / float(max(1, len(a[1])))
        except TypeError:
            return 0.0
    return 0.0


def time_limit(n):
    """End-to-end seconds for an instance of n cities: T(n) = 0.4 * n.

    The budget covers instance reading, initialisation, candidate construction,
    CPU-GPU transfer, search and writing the tour.  There is no cap and no
    per-size level: n=100 -> 40 s, n=1000 -> 400 s.  Every TSP evaluation path
    (probe, screen, full, baseline, final test) uses this same function.
    """
    return 0.4 * n


def io_slack(path):
    """No extra search time: the instance is a small file and its reading is
    part of T(n).  Kept as a plugin hook for other problems."""
    return 0.0


BUILD = r'''set -e
# A heterogeneous solver may bring its own build script: src/build.sh receives the output
# directory as $1 and must leave an executable named solver there.
if [ -f src/build.sh ]; then
  bash src/build.sh "$1"
  if ls src/*.cu >/dev/null 2>&1; then touch "$1/USE_GPU"; fi
  exit 0
fi
# LKH-3 layout: the version tree holds src/ with the LKH sources and the
# single-process adapter (the judge copies v0/src to <build>/src, so the
# problem sources are under src/ again).  The adapter's Makefile links LKH
# into one executable.
if [ -f src/Makefile.epicco ]; then
  make -s -C src -f Makefile.epicco OUT="$1/solver" -j"${SE_BUILD_JOBS:-4}"
  if ls src/*.cu >/dev/null 2>&1; then touch "$1/USE_GPU"; fi
  exit 0
fi
# GPU build when nvcc exists.  TSP_REQUIRE_GPU=1 turns a missing nvcc into a build
# failure instead of silently producing the CPU reference binary.
NVCC="$(command -v nvcc || true)"
if [ -n "$NVCC" ] && ls src/*.cu >/dev/null 2>&1; then
  ARCH="${TSP_ARCH:-sm_70}"
  "$NVCC" -O3 -std=c++17 -arch="$ARCH" -Xcompiler -O3 -o "$1/solver" src/*.cu src/*.cpp -lm
  touch "$1/USE_GPU"
else
  if [ "${TSP_REQUIRE_GPU:-0}" = "1" ]; then
    echo "nvcc not found (or no .cu sources) and TSP_REQUIRE_GPU=1" >&2
    exit 2
  fi
  g++ -O3 -DNDEBUG -std=c++17 -DCPU_ONLY -o "$1/solver" src/*.cpp -lm
fi
'''


def job_opts(inst_path, bindir=None):
    """Ask the evaluation pool for one GPU only when this build uses CUDA.

    The build writes a USE_GPU marker next to the executable; LKH builds have
    no marker and run concurrently on the CPU pool.  A GPU variant therefore
    gets an exclusive device while CPU runs are not serialised behind it.
    """
    if os.environ.get("TSP_GPU", "0") != "1" or os.environ.get("TSP_BACKEND", "") == "cpu":
        return {}
    if bindir is not None:
        import os.path as _p
        if not _p.exists(_p.join(bindir, "USE_GPU")):
            return {}
    return {"gpu": 1}


def run_cmd(bindir, inst_path, sol_path, T, seed, opts=None):
    opts = opts or {}
    cmd = [os.path.join(bindir, "solver"), inst_path, sol_path, "-t", "%.2f" % T, "-seed", str(seed),
           "-progress", sol_path + ".PG.csv"]
    for key in ("starts", "k", "ils", "max_breadth", "max_trials", "runs", "move_type"):
        if opts.get(key) is not None:
            cmd += ["-" + key, str(int(opts[key]))]
    if opts.get("cpu") or os.environ.get("TSP_BACKEND", "") == "cpu":
        cmd += ["-cpu"]
    return cmd


def trace(sol_path, stdout_path):
    out = []
    p = sol_path + ".PG.csv"
    if os.path.exists(p):
        for line in open(p, encoding="utf-8", errors="ignore"):
            q = line.strip().split(";")
            if len(q) >= 2:
                try:
                    out.append((float(q[0]), float(q[1])))
                except ValueError:
                    pass
    return out


if __name__ == "__main__":
    import json
    import sys
    a = sys.argv[1:]
    if len(a) >= 3 and a[0] == "verify":
        print(json.dumps(verify(a[1], a[2])))
    elif len(a) >= 2 and a[0] == "validate":
        print(validate_instance(a[1], int(a[2]) if len(a) > 2 else 1, int(a[3]) if len(a) > 3 else 10**6))
    elif len(a) >= 2 and a[0] == "features":
        print(json.dumps(features(a[1])))
    else:
        print("usage: tsp.py verify <instance> <solution> | validate <instance> [min_n max_n] | features <instance>")
