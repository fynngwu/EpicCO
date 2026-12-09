#!/usr/bin/env bash
# Stop the LKH campaigns, their shared pool, monitors and supervisors.
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT"
POOL="$ROOT/pool_lkh"

for c in lkh_G3 lkh_S5 lkh_S6; do
    [ -d "camp/$c" ] && touch "camp/$c/STOP"
done
[ -d "$POOL" ] && touch "$POOL/STOP"

for pat in '[f]ramework/drive.py .*camp/lkh_' '[f]ramework/judge.py .*camp/lkh_' \
           '[f]ramework/pool.py .*pool_lkh' '[f]ramework/gpu_monitor.py .*pool_lkh' \
           '[f]ramework/health_monitor.py' '[f]ramework/experiment_watchdog.py' \
           '[l]aunch_lkh_islands.sh'; do
    pids=$(pgrep -f "$pat" 2>/dev/null || true)
    [ -n "$pids" ] && kill -TERM $pids 2>/dev/null || true
done
sleep 2
for pat in '[f]ramework/drive.py .*camp/lkh_' '[f]ramework/judge.py .*camp/lkh_' \
           '[f]ramework/pool.py .*pool_lkh'; do
    pids=$(pgrep -f "$pat" 2>/dev/null || true)
    [ -n "$pids" ] && kill -KILL $pids 2>/dev/null || true
done
echo "stopped"
