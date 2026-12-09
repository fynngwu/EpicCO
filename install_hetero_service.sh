#!/usr/bin/env bash
# Install (do NOT start) the systemd user service for the heterogeneous campaign.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/epicco-hetero.service" <<UNIT
[Unit]
Description=EpicCO CPU-GPU heterogeneous TSP campaign
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$ROOT
Environment=PYTHONUNBUFFERED=1
ExecStart=$ROOT/run_hetero_campaign.sh 43200
Restart=on-failure
RestartSec=30
KillMode=mixed
TimeoutStopSec=180

[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
echo "installed epicco-hetero.service (not started). Start with: systemctl --user start epicco-hetero.service"
