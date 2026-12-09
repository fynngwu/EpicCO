#!/usr/bin/env bash
# Stop the GPU-TSP campaigns and their shared pool without touching the CVRP pool.
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT"
POOL="$ROOT/pool_tsp"

for c in tsp_G3 tsp_S5 tsp_S6; do
    [ -d "camp/$c" ] && touch "camp/$c/STOP"
done
[ -d "$POOL" ] && touch "$POOL/STOP"

for pat in 'framework/drive.py .*camp/tsp_' 'framework/judge.py .*camp/tsp_' 'framework/pool.py .*/pool_tsp' 'framework/gpu_monitor.py .*pool_tsp'; do
    pids=$(pgrep -f "$pat" 2>/dev/null || true)
    [ -n "$pids" ] && kill -TERM $pids 2>/dev/null || true
done
sleep 2
for pat in 'framework/drive.py .*camp/tsp_' 'framework/judge.py .*camp/tsp_' 'framework/pool.py .*/pool_tsp' 'framework/gpu_monitor.py .*pool_tsp'; do
    pids=$(pgrep -f "$pat" 2>/dev/null || true)
    [ -n "$pids" ] && kill -KILL $pids 2>/dev/null || true
done
rm -f logs/tsp_monitor.pid
echo "stopped"
