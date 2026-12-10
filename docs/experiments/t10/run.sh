#!/usr/bin/env bash
# Usage: bash run.sh <absolute-experiment-dir> <EpicCO-checkout>
set -euo pipefail
umask 077
root=$(realpath "$1")
cd "$2"
repo=$PWD
stock="$repo/common/tsp-baseline/LKH-2.0.12"

exec 9>"$root/run.lock"
flock -n 9
[[ ! -e "$root/baseline/COMPLETE" ]] || exit 0
mkdir -p "$root"/{baseline,pool}
export SE_ROOT="$root" SE_POOL="$root/pool"
export SE_POOL_CUDA_SLOTS=1 SE_POOL_CUDA_MPS=0
unset SE_POOL_CUDA_DEVICE CUDA_MPS_PIPE_DIRECTORY CUDA_MPS_LOG_DIRECTORY
eval "$(python3 cluster/cpus.py 2)"
[[ "$SE_NPOOL" == 6 ]]

PYTHONPATH="$repo/framework" python3 - "$root" "$stock" <<'PY'
import gzip
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

from problems import tsp

root, stock = map(Path, sys.argv[1:])
cfg = json.loads((root / "config.json").read_text())
subprocess.run(["git", "diff", "--exit-code", cfg["framework_commit"], "--", "framework", "cluster"],
               check=True)
release = stock.with_suffix(".12.tgz")
assert hashlib.sha256(release.read_bytes()).hexdigest() == cfg["stock_sha256"]
with TemporaryDirectory(prefix="t10-source-check-") as tmp:
    subprocess.run(["tar", "-xzf", str(release), "-C", tmp], check=True)
    upstream = Path(tmp) / stock.name
    subprocess.run(["diff", "-qr", str(upstream / "SRC"), str(stock / "SRC")], check=True)
    assert (upstream / "README.txt").read_bytes() == (stock / "README.txt").read_bytes()
assert not list((stock / "CUDA").glob("*.cu"))
assert cfg["budget_s_per_node"] == tsp.time_limit(1)
assert cfg["physical_pool_cores"] == 6
assert len(cfg["bands"]) == 5
instances = root / "instances"
instances.mkdir(exist_ok=True)
bks = {}
for band in cfg["bands"]:
    assert len(band["instances"]) == 2
    for row in band["instances"]:
        assert band["min_n"] <= row["n"] <= band["max_n"]
        path = instances / (row["name"] + ".tsp")
        if not path.exists():
            with urllib.request.urlopen(row["url"], timeout=30) as response:
                data = gzip.decompress(response.read())
            assert hashlib.sha256(data).hexdigest() == row["sha256"]
            path.write_bytes(data)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"]
        assert tsp.size(path) == row["n"]
        bks[row["name"]] = row["bks"]
assert len(bks) == 10
assert {p.stem for p in instances.glob("*.tsp")} == bks.keys()
refs = root / "bks.json"
refs.write_text(json.dumps(bks, indent=2) + "\n")
spec = {
    "problem": "tsp", "pool": str(root / "pool"), "out": str(root / "baseline"),
    "arms": {"lkh2-stock": {"tree": str(stock)}},
    "suites": {"tsplib-t10": {"dir": str(instances), "bks": str(refs), "seeds": [cfg["seed"]]}},
    "tag": "t10-stock", "chunk": 10,
}
path = root / "baseline/spec.json"
if path.exists():
    assert json.loads(path.read_text()) == spec
else:
    path.write_text(json.dumps(spec, indent=2) + "\n")
PY

{
    date -Is
    git rev-parse HEAD
    lscpu
    gcc --version
    make --version
    nvidia-smi --query-gpu=name,driver_version --format=csv
    uptime
} >"$root/baseline/host.txt"
date -Is >"$root/baseline/STARTED"
python3 -u framework/pool.py "$SE_POOL" >"$root/baseline/pool.log" 2>&1 9>&- &
pool_pid=$!
cleanup() {
    kill "$pool_pid" 2>/dev/null || true
    wait "$pool_pid" 2>/dev/null || true
}
trap cleanup EXIT
for attempt in {1..60}; do
    kill -0 "$pool_pid"
    [[ -s "$SE_POOL/pool.hb" ]] && break
    sleep 0.2
done
test -s "$SE_POOL/pool.hb"
cp "$SE_POOL/pool.info" "$root/baseline/pool-info.json"
taskset -c "$SE_SESSION_CPUS" python3 -u framework/final_eval.py "$root/baseline/spec.json"
python3 - "$root/baseline/results.jsonl" <<'PY'
import json
import sys
from pathlib import Path

runs = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
assert len(runs) == len({r["name"] for r in runs}) == 10
PY
date -Is >"$root/baseline/COMPLETE"
