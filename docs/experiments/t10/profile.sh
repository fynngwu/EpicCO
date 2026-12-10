#!/usr/bin/env bash
# Usage: bash profile.sh <absolute-experiment-dir> <EpicCO-checkout>
set -euo pipefail
umask 077
root=$(realpath "$1")
cd "$2"
repo=$PWD
stock="$repo/common/tsp-baseline/LKH-2.0.12"
profile="$root/profile"
exec 9>"$root/profile.lock"
flock -n 9
[[ -s "$root/baseline/COMPLETE" ]]
[[ ! -e "$profile/COMPLETE" ]] || exit 0
mkdir -p "$profile"/{bin,pool}
export SE_ROOT="$root" SE_POOL="$profile/pool"
export SE_POOL_CUDA_SLOTS=1 SE_POOL_CUDA_MPS=0
unset SE_POOL_CUDA_DEVICE CUDA_MPS_PIPE_DIRECTORY CUDA_MPS_LOG_DIRECTORY
eval "$(python3 cluster/cpus.py 2)"
[[ "$SE_NPOOL" == 6 ]]

tmp=$(mktemp -d)
pool_pid=
cleanup() {
    if [[ -n "$pool_pid" ]]; then
        kill "$pool_pid" 2>/dev/null || true
        wait "$pool_pid" 2>/dev/null || true
    fi
    rm -r -- "$tmp"
}
trap cleanup EXIT
cp -R "$stock/SRC" "$tmp/"
mkdir -p "$tmp/SRC/OBJ"
{
    date -Is
    gprof --version
    perf stat -e cpu-clock:u -- true || true
    taskset -c "$SE_SESSION_CPUS" make -C "$tmp/SRC" -j2 -B CC=gcc \
        'CFLAGS=-O3 -Wall -IINCLUDE -DTWO_LEVEL_TREE -g -flto=auto -pg'
} >"$profile/build.log" 2>&1
install -m 0755 "$tmp/LKH" "$profile/bin/solver"
sha256sum "$profile/bin/solver" >"$profile/binary.sha256"

python3 -u framework/pool.py "$SE_POOL" >"$profile/pool.log" 2>&1 9>&- &
pool_pid=$!
for attempt in {1..60}; do
    kill -0 "$pool_pid"
    [[ -s "$SE_POOL/pool.hb" ]] && break
    sleep 0.2
done
test -s "$SE_POOL/pool.hb"
cp "$SE_POOL/pool.info" "$profile/pool-info.json"
date -Is >"$profile/STARTED"
taskset -c "$SE_SESSION_CPUS" python3 -u "$root/profile.py" "$root" "$repo"
