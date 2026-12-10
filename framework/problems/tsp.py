"""Symmetric TSPLIB EUC_2D instances and the native LKH-2 parameter/tour interface."""
import math
import re
from pathlib import Path

NAME = "tsp"
OBJECTIVE = "min"
INSTANCE_GLOB = "*.tsp"

BUILD = r'''set -eu
out=$(realpath "$1")
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT
cp -R SRC "$build_dir/"
mkdir -p "$build_dir/SRC/OBJ"
shopt -s nullglob
cuda_sources=(CUDA/*.cu)
if ((${#cuda_sources[@]})); then
    arch="${SE_CUDA_ARCH:-sm_89}"
    cp -R CUDA "$build_dir/"
    cd "$build_dir"
    mkdir cuda-obj
    for file in CUDA/*.c; do
        gcc -O3 -I SRC/INCLUDE -I CUDA -c "$file" -o "cuda-obj/${file##*/}.o"
    done
    for file in CUDA/*.cc CUDA/*.cpp CUDA/*.cxx; do
        g++ -O3 -std=c++17 -I SRC/INCLUDE -I CUDA -c "$file" -o "cuda-obj/${file##*/}.o"
    done
    for file in "${cuda_sources[@]}"; do
        nvcc -O3 -std=c++17 -arch="$arch" -I SRC/INCLUDE -I CUDA -dc "$file" -o "cuda-obj/${file##*/}.o"
    done
    cat > epicco-cuda.mk <<'MAKE'
.PHONY: epicco-cuda
epicco-cuda: $(OBJ)
	nvcc -arch=$(CUDA_ARCH) -rdc=true -Xcompiler=-flto=auto -o ../LKH $(OBJ) ../cuda-obj/*.o -lm
MAKE
    make -C SRC -j2 -B CC=gcc CUDA_ARCH="$arch" -f Makefile -f ../epicco-cuda.mk epicco-cuda
else
    make -C "$build_dir/SRC" -j2 -B CC=gcc
fi
install -m 0755 "$build_dir/LKH" "$out/solver"
if ((${#cuda_sources[@]})); then
    touch "$out/.cuda"
else
    rm -f -- "$out/.cuda"
fi
'''

_LENGTH = re.compile(r"\bLength\s*=\s*(-?\d+)\b", re.IGNORECASE)
_PROGRESS = re.compile(r"^\s*(?:\*\s*\d+|Run\s+1):\s*Cost\s*=\s*(\d+)(?:,\s*Gap\s*=\s*[-\d.]+%)?,\s*Time\s*=\s*(\d+(?:\.\d+)?)\s+sec\.")


def _header(stream, section):
    headers = {}
    for line in stream:
        line = line.strip()
        if line.upper() == section:
            return headers
        if line:
            key, separator, value = line.partition(":")
            if not separator:
                raise ValueError(f"invalid header before {section}")
            key = key.strip().upper()
            if key == "COMMENT" and key in headers:
                headers[key] += "\n" + value.strip()
            else:
                headers[key] = value.strip()
    raise ValueError(f"missing {section}")


def parse(path):
    with Path(path).open(encoding="utf-8", errors="replace") as stream:
        headers = _header(stream, "NODE_COORD_SECTION")
        if headers["TYPE"].upper() != "TSP" or headers["EDGE_WEIGHT_TYPE"].upper() != "EUC_2D":
            raise ValueError("only symmetric EUC_2D TSP is supported")
        n = int(headers["DIMENSION"])
        coordinates = {}
        for line in stream:
            line = line.strip()
            if line.upper() == "EOF":
                break
            if not line:
                continue
            node, x, y = line.split()
            node = int(node)
            point = (float(x), float(y))
            if node < 1 or node > n or node in coordinates or not all(map(math.isfinite, point)):
                raise ValueError(f"invalid or repeated coordinate for node {node}")
            coordinates[node] = point
    if n < 3 or len(coordinates) != n:
        raise ValueError("coordinate count does not match DIMENSION (minimum three nodes)")
    return coordinates


def size(path):
    return len(parse(path))


def time_limit(n, config=None):
    """End-to-end solver wall-clock budget in seconds."""
    config = config or {}
    limit = float(config.get("wall_budget_s", 0.4 * n)) * float(config.get("time_scale", 1.0))
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError("expected a finite, positive TSP wall-clock budget")
    return limit


def validate_instance(path, lo, hi):
    try:
        n = size(path)
    except (OSError, KeyError, ValueError) as exc:
        return False, str(exc)
    if not lo <= n <= hi:
        return False, f"n={n} outside [{lo}, {hi}]"
    return True, ""


def verify(inst_path, sol_path, opts=None):
    """Check the Hamiltonian cycle and recompute its closed, TSPLIB-rounded length."""
    try:
        coordinates = parse(inst_path)
        with Path(sol_path).open(encoding="utf-8", errors="replace") as stream:
            headers = _header(stream, "TOUR_SECTION")
            if headers["TYPE"].upper() != "TOUR" or int(headers["DIMENSION"]) != len(coordinates):
                raise ValueError("tour type or dimension does not match the instance")
            nodes = stream.read().split()
        if nodes and nodes[-1].upper() == "EOF":
            nodes.pop()
        if not nodes or nodes.pop() != "-1":
            raise ValueError("missing -1 tour terminator")
        tour = list(map(int, nodes))
        if len(tour) != len(coordinates) or set(tour) != coordinates.keys():
            raise ValueError("tour must visit each node exactly once")
        cost = sum(math.floor(math.dist(coordinates[a], coordinates[b]) + 0.5)
                   for a, b in zip(tour, tour[1:] + tour[:1]))
        reported = _LENGTH.search(headers.get("COMMENT", ""))
        if reported and int(reported.group(1)) != cost:
            raise ValueError(f"reported length {reported.group(1)} differs from verified length {cost}")
    except (OSError, KeyError, ValueError, OverflowError) as exc:
        return {"ok": False, "cost": None, "msg": str(exc)}
    return {"ok": True, "cost": cost, "msg": ""}


def run_cmd(bindir, inst_path, sol_path, T, seed, opts=None):
    instance = Path(inst_path).resolve()
    solution = Path(sol_path).absolute()
    if solution.resolve() == instance:
        raise ValueError("tour output must differ from the instance path")
    if not math.isfinite(T) or T <= 0 or seed <= 0:
        raise ValueError("LKH requires a positive time limit and seed")
    if any(c in str(instance) or c in str(solution) for c in "\n\t\r\f"):
        raise ValueError("LKH parameter paths must fit on one line")
    if "$" in str(solution):
        raise ValueError("LKH expands $ in tour output paths")
    runs = (opts or {}).get("lkh_runs", 1)
    if type(runs) is not int or not 1 <= runs < 2**31:
        raise ValueError("lkh_runs must be a positive integer in LKH's range")
    # The native multi-run arm shares preprocessing and keeps publishing global improvements.
    multi_run = f"TOTAL_TIME_LIMIT = {T:.12g}\nSTOP_AT_OPTIMUM = NO\n" if runs > 1 else ""
    params = solution.with_name(solution.name + ".par")
    params.write_text(
        f"PROBLEM_FILE = {instance}\nTOUR_FILE = {solution}\nOUTPUT_TOUR_FILE = {solution}\n"
        f"RUNS = {runs:d}\nSEED = {seed:d}\nTIME_LIMIT = {T:.12g}\nTRACE_LEVEL = 1\n"
        f"{multi_run}",
        encoding="utf-8",
    )
    solution.unlink(missing_ok=True)
    return [str(Path(bindir).absolute() / "solver"), str(params)]


def trace(sol_path, stdout_path):
    """Read improving costs and native LKH search times from its progress log."""
    out = []
    try:
        with Path(stdout_path).open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                match = _PROGRESS.match(line)
                if match:
                    cost, seconds = int(match[1]), float(match[2])
                    if not out or cost < out[-1][1]:
                        out.append((seconds, cost))
    except FileNotFoundError:
        pass
    return out
