#!/usr/bin/env bash
# Usage: bash run.sh <experiment-dir> <EpicCO-checkout> [<batch> <collection/name> ...]
set -euo pipefail
umask 077
root=$(realpath "$1")
repo=$(realpath "$2")
shift 2
batch=${1:-}
state="$root"
if [[ -n "$batch" ]]; then
    [[ "$batch" =~ ^[0-9]{2}$ ]]
    shift
    state="$root/state/$batch"
    mkdir -p "$state"
fi
cd "$repo"

exec 9>"$root/run.lock"
flock -n 9
[[ ! -e "$state/COMPLETE" ]] || exit 0
git diff --exit-code 241082f -- framework cluster
unset SE_POOL_CUDA_DEVICE SE_POOL_WORKER CUDA_MPS_PIPE_DIRECTORY CUDA_MPS_LOG_DIRECTORY
export SE_ROOT="$root" SE_POOL="$root/pool" SE_POOL_CUDA_SLOTS=1 SE_POOL_CUDA_MPS=0
eval "$(python3 cluster/cpus.py 2)"
[[ "$SE_NPOOL" == 6 ]]

if [[ -n "$batch" ]]; then
    test -s "$root/COMPLETE"
    python3 "$root/supplement.py" "$root" "$repo" screening "$batch" "$@"
else
    python3 "$root/screen.py" "$root" "$repo" prepare
fi
{
    date -Is
    git rev-parse HEAD
    lscpu
    uptime
} >"$state/host.txt"
date -Is >"$state/STARTED"
rm -f "$SE_POOL/pool.hb"
python3 -u framework/pool.py "$SE_POOL" >"$state/pool.log" 2>&1 9>&- &
pool_pid=$!
validation_pid=
cleanup() {
    if [[ -n "$validation_pid" ]]; then
        kill "$validation_pid" 2>/dev/null || true
    fi
    kill "$pool_pid" 2>/dev/null || true
    wait "$pool_pid" 2>/dev/null || true
}
trap cleanup EXIT
for ((attempt=0; attempt<60; attempt++)); do
    kill -0 "$pool_pid"
    [[ -s "$SE_POOL/pool.hb" ]] && break
    sleep 0.2
done
test -s "$SE_POOL/pool.hb"
cp "$SE_POOL/pool.info" "$state/pool-info.json"

evaluate() {
    taskset -c "$SE_SESSION_CPUS" python3 -u framework/final_eval.py "$root/$1/spec.json" \
        >"$root/$1/eval.log" 2>&1
}

if [[ -n "$batch" ]]; then
    evaluate "supplement-screening-$batch"
    python3 "$root/supplement.py" "$root" "$repo" validation "$batch"
    evaluate "supplement-validation-$batch"
else
    evaluate screening &
    screen_pid=$!
    # Let the new screening jobs enter the queue first. The known candidates can fill
    # slots while the last screening jobs finish.
    sleep 2
    evaluate validation-t10 &
    validation_pid=$!
    wait "$screen_pid"
    python3 "$root/screen.py" "$root" "$repo" validation
    evaluate validation
    wait "$validation_pid"
    validation_pid=
fi
date -Is >"$state/COMPLETE"
