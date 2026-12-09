#!/usr/bin/env bash
# Live status of the GPU-TSP islands: pool, queue, GPU, and each campaign's committed version.
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT"
POOL="$ROOT/pool_tsp"

echo "=== GPU ==="
nvidia-smi --query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu \
    --format=csv,noheader 2>/dev/null || echo "(no nvidia-smi)"

echo "=== pool ==="
if [ -f "$POOL/pool.info" ]; then cat "$POOL/pool.info"; else echo "(no pool)"; fi
if [ -f "$POOL/pool.hb" ]; then printf 'heartbeat '; cat "$POOL/pool.hb"; echo; fi
printf 'queued %s running %s done %s\n' \
    "$(ls "$POOL/queue" 2>/dev/null | wc -l)" \
    "$(ls "$POOL/running" 2>/dev/null | wc -l)" \
    "$(ls "$POOL/done" 2>/dev/null | wc -l)"

echo "=== campaigns ==="
for c in tsp_G3 tsp_S5 tsp_S6; do
    C="$ROOT/camp/$c"
    [ -d "$C" ] || { echo "$c: (not created)"; continue; }
    python3 - "$C" "$c" <<'PY'
import json, sys, os
from pathlib import Path
C, name = Path(sys.argv[1]), sys.argv[2]
st = {}
try: st = json.loads((C/"priv"/"state.json").read_text())
except Exception: pass
last = {}
try:
    lines = open(C/"priv"/"ledger.jsonl").read().strip().splitlines()
    if lines: last = json.loads(lines[-1])
except Exception: pass
ref = "n/a"
try:
    b = json.loads((C/"priv"/"train_ref.json").read_text())
    vals = [v for v in b.values() if v is not None]
    if vals: ref = min(vals)
except Exception: pass
print("%-7s v%-3s evals=%-4s last=%s refmin=%s" % (
    name, st.get("version", "?"), st.get("evals", "?"),
    (last.get("kind") or last.get("event") or last.get("type") or "-"), ref))
PY
    if [ -f "$C/logs/drive.out" ]; then
        echo "   $(tail -n 1 "$C/logs/drive.out" | cut -c1-160)"
    fi
done

echo "=== last GPU samples ==="
[ -f logs/gpu.csv ] && tail -n 5 logs/gpu.csv || echo "(monitor not started)"
