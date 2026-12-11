#!/usr/bin/env bash
# Local operator commands for a formal TSP development campaign.
set -euo pipefail

usage() { echo "usage: $0 {start|stop|status|logs} <campaign> [t12|t14|t17]" >&2; exit 2; }
[[ $# == 2 || ( $# == 3 && ( $3 == t12 || $3 == t14 || $3 == t17 ) ) ]] || usage
[[ $2 =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]*$ ]] || usage
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
action=$1
name=$2
profile=${3:-formal}
data="$repo/common/tsp-baseline"
export SE_ROOT="$data/experiments/$name"
export SE_POOL="$SE_ROOT/pool"
camp="$SE_ROOT/camp/$name"
members=("$camp")
pools=("$SE_POOL")
if [[ "$profile" == t17 ]]; then
    members=("${camp}_G" "${camp}_S1" "${camp}_S2")
    camp=${members[0]}
    pools=()
    for member in "${members[@]}"; do pools+=("$SE_ROOT/pools/${member##*/}"); done
fi
cd "$repo"

stop_members() {
    for member in "${members[@]}"; do
        [[ ! -d "$member" ]] || touch "$member/STOP"
    done
}

case "$action" in
start)
    if [[ "$profile" != formal && ! -d "$camp" ]]; then
        test -f "$data/$profile/development/task.json" || {
            if [[ "$profile" == t17 ]]; then
                echo "Stage with python3 framework/prepare_tsp_t17.py development '$data/t17/development'" >&2
            else
                echo "Stage development with python3 framework/prepare_tsp_t12.py development --profile $profile" >&2
            fi
            exit 1
        }
    fi
    umask 077
    mkdir -p "$SE_ROOT/common"

    if [[ "$profile" == t14 && ${SE_T14_SERVICE:-} != "$name" ]]; then
        exec 8>"$SE_ROOT/service.lock"
        flock -n 8 || { echo "Campaign launch already in progress" >&2; exit 1; }
        [[ ! -f "$camp/DONE" ]] || { echo "Campaign already finished"; exit 0; }
        PYTHONPATH=framework python3 -c 'import drive; drive.check_wb2api()'
        now=$(date +%s)
        deadline_file="$SE_ROOT/deadline.epoch"
        if [[ ! -f "$deadline_file" ]]; then
            printf '%s\n' "$((now + 43200))" >"$deadline_file.tmp"
            mv "$deadline_file.tmp" "$deadline_file"
        fi
        remaining=$(($(<"$deadline_file") - now))
        (( remaining > 25 )) || { echo "Campaign deadline reached"; exit 1; }
        service_env=(--setenv="SE_T14_SERVICE=$name")
        for var in SE_WB2API_BASE_URL SE_WB2API_TOKEN_FILE SE_TOOLCHAIN SE_TOOLCHAIN_BIN SE_TOOLCHAIN_IN \
                   SE_POOL_CUDA_DEVICE SE_POOL_CUDA_SLOTS SE_POOL_CUDA_MPS SE_CUDA_ARCH \
                   SE_REAL_HOME SE_HIDE SE_JAIL_PATH SE_JAIL_LD; do
            [[ ! -v "$var" ]] || service_env+=(--setenv="$var=${!var}")
        done
        # Reserve time for systemd to kill the whole process group by the fixed deadline.
        systemd-run --user --collect --unit="epicco-t14-$name" --working-directory="$repo" \
            --property=Type=exec --property=KillMode=control-group \
            --property="RuntimeMaxSec=$((remaining - 8))s" --property=TimeoutStopSec=5s \
            "${service_env[@]}" /bin/bash "$repo/framework/tsp_experiment.sh" start "$name" t14 8>&-
        exit
    fi
    exec 9>"$SE_ROOT/launch.lock"
    flock -n 9 || { echo "Campaign launcher already running" >&2; exit 1; }
    if [[ "$profile" != t17 && -f "$camp/DONE" ]]; then echo "Campaign already finished"; exit 0; fi

    export SE_POOL_CUDA_SLOTS="${SE_POOL_CUDA_SLOTS:-2}"
    export SE_POOL_CUDA_MPS="${SE_POOL_CUDA_MPS:-1}"
    [[ "$SE_POOL_CUDA_MPS" == 0 || "$SE_POOL_CUDA_MPS" == 1 ]] || usage
    [[ "$SE_POOL_CUDA_SLOTS" =~ ^[1-9][0-9]*$ ]] || usage
    if [[ "$profile" == t17 ]]; then
        cpu_groups=$(python3 cluster/cpus.py --partition 8 4 4)
        mapfile -t member_cpus <<<"$cpu_groups"
        export SE_POOL_CPU_SLOTS="${SE_POOL_CPU_SLOTS:-physical}"
        [[ "$SE_POOL_CPU_SLOTS" == physical || "$SE_POOL_CPU_SLOTS" == logical ]] || usage
        unset SE_POOL_EXCLUDE
    else
        eval "$(python3 cluster/cpus.py 2)"
        (( SE_POOL_CUDA_SLOTS <= SE_NPOOL )) || { echo "More GPU slots than Pool CPU cores" >&2; exit 1; }
    fi
    export SE_POOL_CUDA_DEVICE
    SE_POOL_CUDA_DEVICE=$(nvidia-smi -i "${SE_POOL_CUDA_DEVICE:-0}" --query-gpu=uuid --format=csv,noheader)
    export SE_TOOLCHAIN="${SE_TOOLCHAIN:-$repo/common/cuda}"
    export SE_TOOLCHAIN_BIN="${SE_TOOLCHAIN_BIN:-$SE_TOOLCHAIN/bin}"
    test -x "$SE_TOOLCHAIN_BIN/nvcc"
    PYTHONPATH=framework python3 -c 'import drive; drive.check_wb2api()'
    for asset in proot tools; do
        [[ -e "$SE_ROOT/common/$asset" ]] || ln -s "$repo/common/$asset" "$SE_ROOT/common/$asset"
    done

    if [[ "$profile" == t17 ]]; then
        PYTHONPATH=framework python3 - "$data/t17/development/task.json" "$name" <<'PY_T17'
import os
import sys
from pathlib import Path
from prepare_tsp_t17 import campaigns

campaigns(Path(sys.argv[1]), sys.argv[2], Path(os.environ["SE_ROOT"]),
          os.environ["SE_POOL_CUDA_SLOTS"], os.environ["SE_POOL_CUDA_MPS"], os.environ["SE_POOL_CPU_SLOTS"])
PY_T17
    elif [[ ! -d "$camp" ]]; then
        task=framework/tasks/tsp_lkh2_formal.json
        paths=("upstream=$data/LKH-2.0.12" "train_dir=$data/t06/development/instances"
               "bks=$data/t06/development/bks.json")
        if [[ "$profile" != formal ]]; then
            task="$data/$profile/development/task.json"
            paths=()
        fi
        python3 framework/setup_camp.py "$name" "$task" --no-fresh "${paths[@]}" \
            "gpu_slots=$SE_POOL_CUDA_SLOTS" \
            "gpu_mps=$([[ $SE_POOL_CUDA_MPS == 1 ]] && echo true || echo false)"
    else
        python3 - "$camp/camp.json" "$profile" <<'PY'
import json, os, sys
from pathlib import Path
camp = json.loads(Path(sys.argv[1]).read_text())
actual = camp.get("research_profile") or ("t12" if camp.get("dataset") == "tsp-lkh2-t12-v1" else "formal")
if actual != sys.argv[2]:
    sys.exit("Resume with the original research profile or use a new campaign name.")
expected = (int(os.environ["SE_POOL_CUDA_SLOTS"]), os.environ["SE_POOL_CUDA_MPS"] == "1")
if (camp.get("gpu_slots", 1), camp.get("gpu_mps", False)) != expected:
    sys.exit("Resume with the original GPU policy or use a new campaign name.")
PY
    fi

    pool_pids=()
    calibration_pid=
    watchdog_pid=
    mps=
    start_pool() {
        local pool=$1 logfile=$2 pid attempt
        shift 2
        mkdir -p "$pool"
        rm -f "$pool/STOP" "$pool/pool.hb"
        "$@" python3 framework/pool.py "$pool" >>"$logfile" 2>&1 9>&- &
        pid=$!
        pool_pids+=("$pid")
        for attempt in {1..30}; do
            kill -0 "$pid" || break
            [[ -s "$pool/pool.hb" ]] && return 0
            sleep 0.2
        done
        echo "Pool did not start: $pool (see $logfile)" >&2
        return 1
    }
    cleanup() {
        local pid
        if [[ -n "$watchdog_pid" ]]; then kill -- "-$watchdog_pid" 2>/dev/null || true; fi
        if [[ -n "$calibration_pid" ]]; then kill -- "-$calibration_pid" 2>/dev/null || true; fi
        for pid in "${pool_pids[@]}"; do kill "$pid" 2>/dev/null || true; done
        for pid in "${pool_pids[@]}"; do wait "$pid" || true; done
        if [[ -n "$mps" ]]; then printf 'quit\n' | nvidia-cuda-mps-control || true; fi
    }
    trap cleanup EXIT
    trap stop_members INT TERM
    for member in "${members[@]}"; do rm -f "$member/STOP"; done
    if [[ "$profile" == t14 ]]; then
        deadline=$(<"$SE_ROOT/deadline.epoch")
        if [[ ! -f "$camp/enh/work/NOTICES.md" ]]; then
            printf 'The 12-hour campaign ends at %s (Asia/Shanghai). Allow time for formal evaluation and its decision.\n' \
                "$(TZ=Asia/Shanghai date -d "@$deadline" '+%F %T')" >"$camp/enh/work/NOTICES.md"
        fi
        # Signal the normal STOP path before the systemd backstop reaps the unit.
        setsid bash -c 'wait_s=$(($1 - $(date +%s) - 25)); (( wait_s <= 0 )) || sleep "$wait_s"; touch "$2"' \
            watchdog "$deadline" "$camp/STOP" 9>&- &
        watchdog_pid=$!
    fi
    if [[ "$SE_POOL_CUDA_MPS" == 1 ]]; then
        mps=$(mktemp -d "/tmp/epicco-mps.XXXXXX")
        export CUDA_MPS_PIPE_DIRECTORY="$mps"
        export CUDA_MPS_LOG_DIRECTORY="$SE_ROOT/mps-log"
        mkdir -p "$CUDA_MPS_LOG_DIRECTORY"
        CUDA_VISIBLE_DEVICES="$SE_POOL_CUDA_DEVICE" nvidia-cuda-mps-control -d 9>&-
        for attempt in {1..30}; do
            [[ -S "$mps/control" ]] && break
            sleep 0.2
        done
        test -S "$mps/control"
    fi
    if [[ "$profile" == t17 ]]; then
        for i in "${!members[@]}"; do
            start_pool "${pools[i]}" "${members[i]}/logs/pool.log" taskset -c "${member_cpus[i]}"
            printf '%s CPUs %s, Pool %s slots, GPU slots %s, MPS %s\n' \
                "${members[i]##*/}" "${member_cpus[i]}" "$SE_POOL_CPU_SLOTS" "$SE_POOL_CUDA_SLOTS" "$SE_POOL_CUDA_MPS"
        done
        pids=()
        for i in "${!members[@]}"; do
            member=${members[i]}
            [[ ! -f "$member/DONE" && ! -f "$member/STOP" ]] || continue
            (
                export SE_SESSION_CPUS=${member_cpus[i]}
                if ! grep -q '^mean over seeds' "$member/logs/calib.out" 2>/dev/null; then
                    taskset -c "$SE_SESSION_CPUS" python3 -u framework/judge.py "$member" calib >"$member/logs/calib.out" 2>&1
                fi
                [[ -f "$member/STOP" ]] || exec taskset -c "$SE_SESSION_CPUS" \
                    python3 -u framework/drive.py "$member" >>"$member/logs/drive.out" 2>&1
            ) 9>&- &
            pids+=("$!")
        done
        result=0
        for pid in "${pids[@]}"; do
            while ! wait "$pid"; do
                result=1
                kill -0 "$pid" 2>/dev/null || break
            done
        done
        exit "$result"
    fi
    start_pool "$SE_POOL" "$SE_ROOT/pool.log"
    printf 'Agent CPUs %s, Pool cores %s, GPU slots %s, MPS %s\n' \
        "$SE_SESSION_CPUS" "$SE_NPOOL" "$SE_POOL_CUDA_SLOTS" "$SE_POOL_CUDA_MPS"
    if ! grep -q '^mean over seeds' "$camp/logs/calib.out" 2>/dev/null; then
        setsid taskset -c "$SE_SESSION_CPUS" python3 -u framework/judge.py "$camp" calib \
            >"$camp/logs/calib.out" 2>&1 9>&- &
        calibration_pid=$!
        while kill -0 "$calibration_pid" 2>/dev/null; do
            [[ ! -f "$camp/STOP" ]] || exit 0
            sleep 1
        done
        wait "$calibration_pid"
        calibration_pid=
    fi
    [[ ! -f "$camp/STOP" ]] || exit 0
    taskset -c "$SE_SESSION_CPUS" python3 -u framework/drive.py "$camp" >>"$camp/logs/drive.out" 2>&1 9>&-
    ;;
stop)
    [[ -d "$camp" ]] || { echo "No such campaign" >&2; exit 1; }
    stop_members
    ;;
status)
    [[ -f "$camp/camp.json" ]] || { echo "No such campaign" >&2; exit 1; }
    for i in "${!members[@]}"; do
        member=${members[i]}
        [[ -f "$member/camp.json" ]] || continue
        if [[ "$profile" == t17 ]]; then printf '\n%s\n' "${member##*/}"; fi
        python3 framework/judge.py "$member" status
        for file in "$member/priv/drive.json" "${pools[i]}/pool.info" "${pools[i]}/pool.hb"; do
            if [[ -f "$file" ]]; then printf '\n%s\n' "$file"; cat "$file"; printf '\n'; fi
        done
    done
    if [[ -f "$SE_ROOT/deadline.epoch" ]]; then
        printf 'Campaign deadline %s (Asia/Shanghai)\n' \
            "$(TZ=Asia/Shanghai date -d "@$(<"$SE_ROOT/deadline.epoch")" '+%F %T')"
    fi
    if [[ -f "$camp/priv/ledger.jsonl" ]]; then
        python3 - "$camp/priv/ledger.jsonl" <<'PY_STATUS'
import json, sys
from pathlib import Path

for line in reversed(Path(sys.argv[1]).read_text().splitlines()):
    try:
        row = json.loads(line)
    except ValueError:
        continue
    if row.get("type") == "eval" and row.get("wall", 0) > 0:
        print("Latest eval_%03d: %d solver runs in %.1fs after build (%.1f runs/min)" %
              (row["id"], row["runs"], row["wall"], 60 * row["runs"] / row["wall"]))
        break
PY_STATUS
    fi
    nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv
    ;;
logs)
    [[ -d "$camp/logs" ]] || { echo "No such campaign" >&2; exit 1; }
    files=()
    for member in "${members[@]}"; do
        files+=("$member/logs/drive.log" "$member/logs/judge.log" "$member/priv/ledger.jsonl")
        if [[ "$profile" == t17 ]]; then files+=("$member/logs/pool.log"); fi
    done
    tail -n 15 -F "${files[@]}"
    ;;
*) usage ;;
esac
