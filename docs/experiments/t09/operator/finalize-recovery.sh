#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$HOME/epicco-research"
base=241082f12827e950a9f25b08dce35d26d333ea34
git diff --quiet "$base" -- framework cluster
root="$PWD/common/tsp-baseline/experiments/t09-hetero"
camp="$root/camp/t09-hetero"
out="$root/held-out"
export SE_ROOT="$root"
export SE_POOL="$root/held-out-pool"
[[ $(date +%s) -ge $(<"$root/deadline.epoch") ]]
exec 9>"$root/finalize.lock"
flock -n 9
[[ ! -f "$out/COMPLETE" ]] || exit 0

# Wait for all development writers to exit before freezing and taking the archive.
if systemctl --user is-active --quiet epicco-t09.service; then
    systemctl --user stop epicco-t09.service
fi
[[ $(systemctl --user show epicco-t09.service -p ActiveState --value) =~ ^(inactive|failed)$ ]]
mkdir -p "$root/frozen" "$out"
PYTHONPATH="$PWD/framework" python3 - "$root" "$camp" "$base" <<'PY'
import json
import shutil
import sys
from pathlib import Path

from judge import tree_hash

root, camp = map(Path, sys.argv[1:3])
deadline = int((root / "deadline.epoch").read_text())
ledger = [json.loads(line) for line in (camp / "priv/ledger.jsonl").read_text().splitlines()]
calibration = next(row for row in ledger if row["type"] == "calib")
commits = [row for row in ledger if row["type"] == "commit" and row["t"] < deadline]
chosen = commits[-1] if commits else calibration
version = chosen.get("version", 0)
source = camp / f"priv/versions/v{version}/src"
frozen = root / "frozen"
assert tree_hash(source) == chosen["hash"], "Accepted tree does not match the Judge's ledger"
manifest = frozen / "version.json"
metadata = {
    "base": sys.argv[3], "version": version, "tree_hash": chosen["hash"],
    "accepted_at_epoch": chosen["t"], "note": chosen.get("note"),
    "wall_deadline_epoch": deadline,
}
if manifest.exists():
    assert json.loads(manifest.read_text()) == metadata
else:
    shutil.copytree(source, frozen / "src", symlinks=True, dirs_exist_ok=True)
    assert tree_hash(frozen / "src") == chosen["hash"]
    manifest.write_text(json.dumps(metadata, indent=2) + "\n")
    manifest.chmod(0o400)
assert tree_hash(frozen / "src") == chosen["hash"]
print(json.dumps(metadata))
PY
if [[ ! -e "$root/development.tar.zst" ]]; then
    journalctl --user -u epicco-t09.service -u epicco-t09-cutoff.service --no-pager >"$root/development-service.log"
    tar -C "$root" --exclude='camp/t09-hetero/enh/.epicco-go-shell' \
        --exclude='common/empty/agent' --exclude='common/proot_tmp' -I 'zstd -T2' -cf "$root/development.tar.zst.recovery-partial" \
        camp pool common mps-log pool.log development-service.log frozen \
        started.epoch deadline.epoch final-eval-reserve.epoch start.sh finalize.sh
    tar -I zstd -tf "$root/development.tar.zst.recovery-partial" >/dev/null
    mv "$root/development.tar.zst.recovery-partial" "$root/development.tar.zst"
fi
(cd "$root" && sha256sum development.tar.zst >development.tar.zst.sha256)

# Exclude development MPS, even if the launcher required a forced stop.
if pgrep -u "$UID" -f '^([^ ]*/)?nvidia-cuda-mps-(control|server)( |$)' >/dev/null; then
    echo "A CUDA MPS process is still running. Held-out evaluation is deferred." >&2
    exit 1
fi
unset CUDA_MPS_PIPE_DIRECTORY CUDA_MPS_LOG_DIRECTORY
eval "$(python3 cluster/cpus.py 2)"
[[ $SE_NPOOL == 6 ]]
export SE_POOL_CUDA_MPS=0 SE_POOL_CUDA_SLOTS=1
export SE_POOL_CUDA_DEVICE
SE_POOL_CUDA_DEVICE=$(nvidia-smi -i 0 --query-gpu=uuid --format=csv,noheader)
export SE_TOOLCHAIN_BIN="$PWD/common/cuda/bin"
mkdir -p "$SE_POOL"
rm -f "$SE_POOL/pool.hb"
python3 framework/pool.py "$SE_POOL" >>"$out/pool.log" 2>&1 9>&- &
pool_pid=$!
cleanup() {
    kill "$pool_pid" 2>/dev/null || true
    wait "$pool_pid" 2>/dev/null || true
}
trap cleanup EXIT
for attempt in {1..50}; do
    kill -0 "$pool_pid"
    [[ -s "$SE_POOL/pool.hb" ]] && break
    sleep 0.2
done
test -s "$SE_POOL/pool.hb"

# This is the first use of the operator-only holdout by T09.
PYTHONPATH="$PWD/framework" python3 - "$root" "$out" "$SE_POOL" "$PWD" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

root, out, pool, repo = map(Path, sys.argv[1:])
test = repo / "common/tsp-baseline/t06/test"
spec = json.loads((test / "final-spec.json").read_text())
groups = json.loads((repo / "framework/tasks/tsp_lkh2_splits.json").read_text())
pinned = {row["name"]: row for group in groups for row in group["test"]}
suite = spec["suites"]["held-out"]
assert Path(suite["dir"]) == test / "instances"
assert Path(suite["bks"]) == test / "bks.json"
assert suite["seeds"] == [101, 102, 103] and suite.get("time_scale", 1.0) == 1.0
assert len(pinned) == 10
assert {p.stem for p in Path(suite["dir"]).glob("*.tsp")} == set(pinned)
assert json.loads((test / "bks.json").read_text()) == {name: row["cost"] for name, row in pinned.items()}
for name, row in pinned.items():
    assert hashlib.sha256((test / "instances" / f"{name}.tsp").read_bytes()).hexdigest() == row["sha256"]
frozen = root / "frozen"
version = json.loads((frozen / "version.json").read_text())["version"]
original = root / "camp/t09-hetero/priv/versions/v0/src"
spec.update(
    out=str(out), pool=str(pool), tag="t09-held-out", chunk=12,
    arms={"original": {"tree": str(original)}, f"frozen-v{version}": {"tree": str(frozen / "src")}},
)
path = out / "spec.json"
if path.exists():
    assert json.loads(path.read_text()) == spec, "Held-out specification changed"
else:
    path.write_text(json.dumps(spec, indent=2) + "\n")
PY
python3 -u framework/final_eval.py "$out/spec.json"
python3 framework/final_tables.py "$out"
PYTHONPATH="$PWD/framework" python3 - "$out" <<'PY'
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median

from tsp_protocol import PROTOCOL, time_to_target

out = Path(sys.argv[1])
spec = json.loads((out / "spec.json").read_text())
s = spec["suites"]["held-out"]
candidate = next(arm for arm in spec["arms"] if arm != "original")
rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
expected = {(arm, path.stem, seed) for arm in spec["arms"] for path in Path(s["dir"]).glob("*.tsp")
            for seed in s["seeds"]}
index = {(r["arm"], r["name"], r["seed"]): r for r in rows}
assert len(rows) == len(expected) == 60 and index.keys() == expected
assert all(r["protocol"] == PROTOCOL and r["T"] == .4 * r["n"] for r in rows)
paired = []
for _, name, seed in sorted(key for key in expected if key[0] == "original"):
    a, b = index[candidate, name, seed], index["original", name, seed]
    assert a["T"] == b["T"] and a["suite"] == b["suite"] == "held-out"
    target = b["cost"] if b["ok"] else None
    paired.append({
        "instance": name, "seed": seed, "budget_s": b["T"], "baseline_verified": b["ok"],
        "frozen_verified": a["ok"], "baseline_cost": target, "frozen_cost": a["cost"],
        "relative_cost_change_pct": 100 * (a["cost"] - target) / target if a["ok"] and target else None,
        "baseline_time_to_baseline_cost_s": time_to_target(b, target),
        "frozen_time_to_baseline_cost_s": time_to_target(a, target),
    })
with (out / "paired.csv").open("w", newline="") as file:
    writer = csv.DictWriter(file, fieldnames=paired[0].keys())
    writer.writeheader()
    writer.writerows(paired)
costs = [p["relative_cost_change_pct"] for p in paired if p["relative_cost_change_pct"] is not None]
times = [(p["baseline_time_to_baseline_cost_s"], p["frozen_time_to_baseline_cost_s"]) for p in paired
         if p["baseline_time_to_baseline_cost_s"] is not None and p["frozen_time_to_baseline_cost_s"] is not None]
summary = {
    "runs": len(rows), "pairs": len(paired), "verified_pairs": len(costs),
    "failed_runs": {arm: sum(r["arm"] == arm and not r["ok"] for r in rows) for arm in spec["arms"]},
    "final_cost_pair_counts": dict(Counter("better" if x < 0 else "worse" if x > 0 else "tied" for x in costs)),
    "mean_relative_final_cost_change_pct": mean(costs) if costs else None,
    "pairs_reaching_baseline_final_cost_in_both_arms": len(times),
    "median_wall_seconds_saved_among_common_target_pairs": median(a - b for a, b in times) if times else None,
}
(out / "paired-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary))
PY
date -Is >"$out/COMPLETE"
