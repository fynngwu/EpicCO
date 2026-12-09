#!/usr/bin/env bash
# Supervisor for the whole 12-hour run.  Safe to start under a systemd user
# service or tmux: a restart resumes the same deadline and the campaigns'
# on-disk checkpoints.
#
#   ./run_lkh_campaign.sh [seconds]
#
# The deadline is fixed once in logs/lkh_deadline; a later restart of this
# script keeps it, so a crash cannot extend the 12-hour budget.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT"
mkdir -p logs

DUR=${1:-43200}
NOW=$(date +%s)
if [ -f logs/lkh_deadline ]; then
    DL=$(cat logs/lkh_deadline)
    [ "$DL" -gt "$NOW" ] 2>/dev/null || DL=$(( NOW + DUR ))
else
    DL=$(( NOW + DUR ))
fi
export SE_DEADLINE="$DL"
echo "$DL" > logs/lkh_deadline
[ -f logs/lkh_start ] || date +%s > logs/lkh_start

echo "$(date '+%F %T') supervisor start, deadline $(date -d @$DL '+%F %T')" >> logs/lkh_supervisor.log
python3 -u framework/health_monitor.py logs/lkh_health.json 30 >> logs/lkh_health.log 2>&1 &
HEALTH=$!
python3 -u framework/experiment_watchdog.py >> logs/lkh_watchdog.log 2>&1 &
WD=$!
cleanup() { kill $HEALTH $WD 2>/dev/null || true; }
trap cleanup EXIT

while [ "$(date +%s)" -lt "$DL" ]; do
    ./launch_lkh_islands.sh >> logs/lkh_supervisor.log 2>&1
    rc=$?
    echo "$(date '+%F %T') launch exited rc=$rc" >> logs/lkh_supervisor.log
    [ "$(date +%s)" -ge "$DL" ] && break
    # all three campaigns finished on their own?
    done_n=0
    for c in lkh_G3 lkh_S5 lkh_S6; do [ -f "camp/$c/DONE" ] && done_n=$((done_n + 1)); done
    if [ "$done_n" -eq 3 ]; then
        echo "$(date '+%F %T') all campaigns DONE" >> logs/lkh_supervisor.log
        break
    fi
    ./stop_lkh.sh >> logs/lkh_supervisor.log 2>&1 || true
    sleep 20
done

for c in lkh_G3 lkh_S5 lkh_S6; do [ -d "camp/$c" ] && touch "camp/$c/STOP"; done
[ -d pool_lkh ] && touch pool_lkh/STOP
./stop_lkh.sh >> logs/lkh_supervisor.log 2>&1 || true
echo "$(date '+%F %T') supervisor finished" >> logs/lkh_supervisor.log
