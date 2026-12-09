#!/usr/bin/env bash
# One-click start of the three GPU-TSP islands on one machine/container.
#
#   ./launch_tsp_islands.sh              # start (or resume) all three campaigns
#   SE_GPU_IDS=0,1 ./launch_tsp_islands.sh
#   TSP_ALLOW_CPU=1 ./launch_tsp_islands.sh   # wiring test only: CPU reference, never a GPU result
#
# One GPU-aware evaluation pool is shared by the three campaigns: a run gets a whole GPU
# for itself and waits in the pool until one is free, so two timed runs never share a device.
set -eo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT"
export SE_ROOT="$ROOT"
source cluster/env.sh
NPHYS=$(python3 - <<'PY'
import os
seen=set()
for c in os.sched_getaffinity(0):
    try: seen.add(open("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list"%c).read().strip())
    except OSError: seen.add(str(c))
print(len(seen))
PY
)
SESSION_CORES=$(( NPHYS >= 8 ? 6 : 2 ))
[ "$NPHYS" -le 2 ] && SESSION_CORES=1
eval "$(python3 cluster/cpus.py "$SESSION_CORES")"
export SE_POOL="$SE_ROOT/pool_tsp"
export SE_GPU_IDS="${SE_GPU_IDS:-$(nvidia-smi --query-gpu=index --format=csv,noheader 2>/dev/null | paste -sd, -)}"
export SE_GPU_SHARE="${SE_GPU_SHARE:-1}"
export TSP_GPU=1
export TSP_REQUIRE_GPU=1

if [ -z "$SE_GPU_IDS" ]; then
    if [ "${TSP_ALLOW_CPU:-0}" = "1" ]; then
        echo "[WARN] no GPU found: running the CPU reference for wiring only (NOT a GPU result)"
        export TSP_GPU=0 TSP_REQUIRE_GPU=0 TSP_BACKEND=cpu
    else
        echo "[ERROR] no GPU found (nvidia-smi returned no device)."
        echo "        Allocate a GPU container in the SothisAI portal, or set TSP_ALLOW_CPU=1 for a wiring test."
        exit 1
    fi
fi
if command -v nvcc >/dev/null 2>&1; then
    export TSP_ARCH="${TSP_ARCH:-sm_$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | head -1 | tr -d '.')}"
    [ "$TSP_ARCH" = "sm_" ] && export TSP_ARCH=sm_70
    export SE_JAIL_PATH="$PATH"   # the agent's self-check build sees the same nvcc as the judge
else
    if [ "${TSP_ALLOW_CPU:-0}" != "1" ]; then
        echo "[ERROR] nvcc is not on PATH. Put the container's CUDA toolkit on PATH (e.g. export PATH=/usr/local/cuda/bin:\$PATH)."
        exit 1
    fi
fi
echo "GPUs: ${SE_GPU_IDS:-none} | share per GPU: $SE_GPU_SHARE | arch: ${TSP_ARCH:-cpu} | pool: $SE_POOL"

mkdir -p logs
exec 9>logs/tsp_islands.lock
flock -n 9 || { echo "[ERROR] another TSP launcher is running"; exit 1; }

# refuse to start on a pool that still has work from another experiment
if find "$SE_POOL/queue" "$SE_POOL/running" "$SE_POOL"/running_w* \
    -name '*.json' -print -quit 2>/dev/null | grep -q .; then
    echo "[ERROR] the TSP pool still has jobs; run ./stop_tsp.sh first or wait"
    exit 1
fi

# restart a previous pool if it is still alive
if [ -f "$SE_POOL/pool.info" ]; then
    OLD_PID=$(python3 -c \
        'import json; print(json.load(open("'"$SE_POOL"'/pool.info"))["pid"])' 2>/dev/null || true)
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        ps -p "$OLD_PID" -o args= | grep -F "framework/pool.py $SE_POOL" >/dev/null || {
            echo "[ERROR] pool.info points at a process that is not the TSP pool"; exit 1; }
        kill -TERM "$OLD_PID"
        for _ in {1..30}; do kill -0 "$OLD_PID" 2>/dev/null || break; sleep 1; done
        kill -0 "$OLD_PID" 2>/dev/null && { echo "[ERROR] old pool did not exit"; exit 1; }
    fi
fi
rm -f "$SE_POOL/STOP" "$SE_POOL/pool.hb"

python3 -u framework/pool.py "$SE_POOL" > logs/tsp_island_pool.log 2>&1 &
sleep 3
cat "$SE_POOL/pool.info"
test -s "$SE_POOL/pool.hb"

ISLANDS=(tsp_G3 tsp_S5 tsp_S6)
TASKS=(tsp_isl3_G.json tsp_isl3_S5.json tsp_isl3_S6.json)

# calibration: the original solver on this GPU, 3 seeds on every training instance
PIDS=()
for i in 0 1 2; do
    island="${ISLANDS[$i]}"
    C="$SE_ROOT/camp/$island"
    if [ ! -d "$C" ]; then
        python3 framework/setup_camp.py "$island" "framework/tasks/${TASKS[$i]}" \
            pool="$SE_POOL" budget_h=12 >/dev/null
    fi
    python3 framework/set_opts.py "$C" pool="$SE_POOL" budget_h=12
    rm -f "$C/STOP"
    (
        if ! grep -q "mean over seeds" "$C/logs/calib.out" 2>/dev/null; then
            echo "[$island] calibration"
            python3 -u framework/judge.py "$C" calib > "$C/logs/calib.out" 2>&1
        fi
        grep -q "mean over seeds" "$C/logs/calib.out"
        echo "[$island] calibration done"
    ) &
    PIDS+=("$!")
done
for pid in "${PIDS[@]}"; do wait "$pid"; done
echo "[OK] all TSP islands calibrated"

# GPU monitor (utilization, memory, pool queue, per-campaign progress)
python3 -u framework/gpu_monitor.py "$SE_POOL" "${ISLANDS[@]}" \
    > logs/tsp_monitor.out 2>&1 &
echo $! > logs/tsp_monitor.pid

# the three agent sessions share the CPUs set aside by cluster/cpus.py
mapfile -t CPU_GROUPS < <(python3 - "$SE_SESSION_CPUS" <<'PY'
import sys
c=[x for x in sys.argv[1].split(',') if x]
k=max(1, len(c)//3)
for i in range(3):
    g=c[i*k:(i+1)*k] if i<2 else c[2*k:]
    print(','.join(g))
PY
)
PIDS=()
for i in 0 1 2; do
    island="${ISLANDS[$i]}"
    C="$SE_ROOT/camp/$island"
    SE_SESSION_CPUS="${CPU_GROUPS[$i]}" \
        python3 -u framework/drive.py "$C" > "$C/logs/drive.out" 2>&1 &
    PIDS+=("$!")
    echo "[START] $island PID=$!"
done
wait
