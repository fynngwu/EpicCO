#!/usr/bin/env bash
# Deploy the heterogeneous research branch to a separate server directory.
#   REMOTE=gpu-server ./deploy_hetero.sh
# The live LKH experiment directory is copied once (excluding its runtime state)
# and then only the files of this branch are updated.
set -euo pipefail
LOCAL="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REMOTE="${REMOTE:-gpu-server}"
DEST="${DEST:-/home/wufy/epicco-hetero}"

ssh "$REMOTE" "mkdir -p '$DEST'"
rsync -a --exclude 'camp/' --exclude 'pool_lkh/' --exclude 'pool_hetero*/' \
    --exclude 'logs/' --exclude 'results/' "$LOCAL/" "$REMOTE:$DEST/"

FILES=(
  framework/pool.py framework/judge.py framework/problems/tsp.py
  framework/health_monitor.py framework/experiment_watchdog.py
  framework/finalize_lkh.py framework/finalize_hetero.py framework/hetero_baseline.py
  framework/tasks/make_hetero_tsp_tasks.py
  framework/tasks/hetero_tsp_G4.json framework/tasks/hetero_tsp_S5.json framework/tasks/hetero_tsp_S6.json
  framework/prompts/enhance_hetero_tsp.md
  tests/validate_hetero_resources.py tests/hetero_probe.cu
  docs/hetero-tsp-knowledge.md docs/hetero-tsp-prep-report.md docs/hetero-tsp-protocol.md
  launch_hetero_islands.sh status_hetero.sh stop_hetero.sh run_hetero_campaign.sh install_hetero_service.sh
  README.md data/make_tsp_large.py data/fetch_tsplib.sh
)
cd "$LOCAL"
rsync -a --relative "${FILES[@]}" "$REMOTE:$DEST/"
ssh "$REMOTE" "cd '$DEST' && mkdir -p logs results && chmod +x launch_hetero_islands.sh status_hetero.sh stop_hetero.sh run_hetero_campaign.sh install_hetero_service.sh data/fetch_tsplib.sh"
echo "deployed to $REMOTE:$DEST"
