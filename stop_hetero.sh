#!/usr/bin/env bash
# Stop the LKH campaigns, their shared pool, monitors and supervisors.
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT"
POOL="$ROOT/pool_hetero"

for c in hetero_G4 hetero_S5 hetero_S6; do
    [ -d "camp/$c" ] && touch "camp/$c/STOP"
done
[ -d "$POOL" ] && touch "$POOL/STOP"

for pat in '[f]ramework/drive.py .*camp/hetero_' '[f]ramework/judge.py .*camp/hetero_' \
           '[f]ramework/pool.py .*pool_hetero' '[f]ramework/gpu_monitor.py .*pool_hetero' \
           '[f]ramework/health_monitor.py' '[f]ramework/experiment_watchdog.py' \
           '[l]aunch_hetero_islands.sh'; do
    pids=$(pgrep -f "$pat" 2>/dev/null || true)
    [ -n "$pids" ] && kill -TERM $pids 2>/dev/null || true
done
sleep 2
for pat in '[f]ramework/drive.py .*camp/hetero_' '[f]ramework/judge.py .*camp/hetero_' \
           '[f]ramework/pool.py .*pool_hetero'; do
    pids=$(pgrep -f "$pat" 2>/dev/null || true)
    [ -n "$pids" ] && kill -KILL $pids 2>/dev/null || true
done
echo "stopped"
