#!/usr/bin/env bash
# One-click start (or resume) of the three LKH-3 TSP islands.
#
#   SE_DEADLINE=<epoch> ./launch_hetero_islands.sh
#
# One shared evaluation pool serves all three campaigns.  Every run is one
# process on one physical core; a run whose build contains CUDA gets the whole
# RTX 4060 for itself, so timed runs never share a device.  The agent sessions
# are pinned to three cores outside the pool.
set -eo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT"
export SE_ROOT="$ROOT"
source cluster/env.sh

NOW=$(date +%s)
export SE_DEADLINE="${SE_DEADLINE:-$(( NOW + 43200 ))}"

NPHYS=$(python3 - <<'PY'
import os
seen=set()
for c in os.sched_getaffinity(0):
    try: seen.add(open("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list"%c).read().strip())
    except OSError: seen.add(str(c))
print(len(seen))
PY
)
# Three sessions, each on its own whole physical cores.  Do not place a session on an SMT sibling of a
# pool core: siblings compete for the same execution units, and a pinned timed run then loses CPU time
# (measured ~8% at n=1000) even though the deadline is wall clock.  The pool keeps NPHYS-3 cores; a
# 4-core island and a 1-core island run together, and a second 4-core island waits for a free slot.
SESSION_CORES=$(( NPHYS >= 4 ? 3 : 1 ))
eval "$(python3 cluster/cpus.py cores "$SESSION_CORES")"

export SE_POOL="$ROOT/pool_hetero"
export SE_GPU_IDS="${SE_GPU_IDS:-$(nvidia-smi --query-gpu=index --format=csv,noheader 2>/dev/null | paste -sd, -)}"
export SE_GPU_SHARE="${SE_GPU_SHARE:-1}"
export TSP_GPU=1
export TSP_REQUIRE_GPU=0
if command -v nvcc >/dev/null 2>&1 && [ -n "$SE_GPU_IDS" ]; then
    export TSP_ARCH="${TSP_ARCH:-sm_$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | head -1 | tr -d '.')}"
fi
echo "$(date '+%F %T') launch: ${SE_NCPU} CPUs / ${SE_NPHYS} physical, pool ${SE_NPOOL}, sessions ${SE_SESSION_CPUS}, GPUs '${SE_GPU_IDS}', arch ${TSP_ARCH:-cpu}, deadline $(date -d @$SE_DEADLINE '+%F %T')"

mkdir -p logs
exec 9>logs/hetero_islands.lock
flock -n 9 || { echo "[ERROR] another LKH launcher is running"; exit 1; }

ISLANDS=(hetero_G4 hetero_S5 hetero_S6)
TASKS=(hetero_tsp_G4.json hetero_tsp_S5.json hetero_tsp_S6.json)

# The pool may still hold a previous run's files; only stop it if it is ours.
if [ -f "$SE_POOL/pool.info" ]; then
    OLD_PID=$(python3 -c 'import json; print(json.load(open("'"$SE_POOL"'/pool.info"))["pid"])' 2>/dev/null || true)
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        ps -p "$OLD_PID" -o args= | grep -F "framework/pool.py $SE_POOL" >/dev/null || {
            echo "[ERROR] pool.info points at a foreign process"; exit 1; }
        kill -TERM "$OLD_PID" 2>/dev/null || true
        for _ in {1..30}; do kill -0 "$OLD_PID" 2>/dev/null || break; sleep 1; done
    fi
fi
if find "$SE_POOL/queue" "$SE_POOL/running" "$SE_POOL"/running_w* -name '*.json' -print -quit 2>/dev/null | grep -q .; then
    echo "[ERROR] the LKH pool still has jobs; run ./stop_hetero.sh first"; exit 1
fi
rm -f "$SE_POOL/STOP" "$SE_POOL/pool.hb"

# pool supervisor: restarts the pool if it dies, until STOP or the deadline
(
    while [ "$(date +%s)" -lt "$SE_DEADLINE" ] && [ ! -e "$SE_POOL/STOP" ]; do
        python3 -u framework/pool.py "$SE_POOL" >> logs/hetero_pool.log 2>&1 || true
        sleep 2
    done
) &
POOL_SUP=$!
trap 'touch "$SE_POOL/STOP" 2>/dev/null; kill $POOL_SUP 2>/dev/null' EXIT
for _ in {1..30}; do [ -s "$SE_POOL/pool.hb" ] && break; sleep 1; done
test -s "$SE_POOL/pool.hb" || { echo "[ERROR] pool did not start"; exit 1; }
cat "$SE_POOL/pool.info"

# calibration: the original LKH on the frozen development set, once per island
PIDS=()
for i in 0 1 2; do
    island="${ISLANDS[$i]}"
    C="$ROOT/camp/$island"
    if [ ! -d "$C" ]; then
        python3 framework/setup_camp.py "$island" "framework/tasks/${TASKS[$i]}" \
            pool="$SE_POOL" budget_h=12 >/dev/null
    fi
    python3 framework/set_opts.py "$C" pool="$SE_POOL" budget_h=12 >/dev/null
    rm -f "$C/STOP"
    (
        mkdir -p "$C/logs"
        if ! grep -q "mean over seeds" "$C/logs/calib.out" 2>/dev/null; then
            echo "[$island] calibration"
            python3 -u framework/judge.py "$C" calib > "$C/logs/calib.out" 2>&1 || true
        fi
        grep -q "mean over seeds" "$C/logs/calib.out" && echo "[$island] calibration done" || {
            echo "[$island] CALIBRATION FAILED"; tail -20 "$C/logs/calib.out"; }
    ) &
    PIDS+=("$!")
done
for pid in "${PIDS[@]}"; do wait "$pid"; done

# GPU / pool monitor
(
    while [ "$(date +%s)" -lt "$SE_DEADLINE" ] && [ ! -e "$SE_POOL/STOP" ]; do
        python3 -u framework/gpu_monitor.py "$SE_POOL" "${ISLANDS[@]}" >> logs/hetero_monitor.out 2>&1 || true
        sleep 5
    done
) &
MON_SUP=$!

# split the three session cores one per island
mapfile -t CPU_GROUPS < <(python3 - "$SE_SESSION_CPUS" <<'PY'
import sys
c=[x for x in sys.argv[1].split(',') if x]
for i in range(3):
    print(c[i] if i < len(c) else (c[0] if c else ''))
PY
)

PIDS=()
for i in 0 1 2; do
    island="${ISLANDS[$i]}"
    C="$ROOT/camp/$island"
    (
        quick=0
        while [ "$(date +%s)" -lt "$SE_DEADLINE" ] && [ ! -e "$C/STOP" ] && [ ! -e "$C/DONE" ]; do
            t0=$(date +%s)
            SE_SESSION_CPUS="${CPU_GROUPS[$i]}" python3 -u framework/drive.py "$C" >> "$C/logs/drive.out" 2>&1 || true
            dt=$(( $(date +%s) - t0 ))
            if [ "$dt" -lt 30 ]; then quick=$((quick + 1)); else quick=0; fi
            [ -e "$C/DONE" ] && break
            [ "$quick" -ge 3 ] && { echo "[$island] driver exits immediately three times; leaving it stopped" >> "$C/logs/drive.out"; break; }
            sleep 5
        done
    ) &
    PIDS+=("$!")
    echo "[START] $island supervisor PID=$!"
done

for pid in "${PIDS[@]}"; do wait "$pid"; done
touch "$SE_POOL/STOP" 2>/dev/null || true
kill "$MON_SUP" 2>/dev/null || true
echo "$(date '+%F %T') all island supervisors have ended"
