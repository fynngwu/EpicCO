#!/usr/bin/env bash
# Live status of the LKH islands: GPU, pool, campaigns, tokens, health.
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT"
export SE_ROOT="$ROOT"
source cluster/env.sh
POOL="$ROOT/pool_hetero"

echo "=== deadline ==="
if [ -f logs/hetero_deadline ]; then
    DL=$(cat logs/hetero_deadline)
    python3 - "$DL" <<'PY'
import sys, time
dl = float(sys.argv[1]); left = dl - time.time()
print("deadline %s  remaining %.1f h" % (time.strftime("%F %T", time.localtime(dl)), left / 3600.0))
PY
else
    echo "(not started)"
fi

echo "=== GPU ==="
nvidia-smi --query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,clocks_throttle_reasons.active \
    --format=csv,noheader 2>/dev/null || echo "(no nvidia-smi)"

echo "=== pool ==="
[ -f "$POOL/pool.info" ] && cat "$POOL/pool.info" || echo "(no pool)"
[ -f "$POOL/pool.hb" ] && { printf 'heartbeat '; cat "$POOL/pool.hb"; echo; }
printf 'queued %s running %s done %s\n' \
    "$(ls "$POOL/queue" 2>/dev/null | wc -l)" \
    "$(ls "$POOL/running" 2>/dev/null | wc -l)" \
    "$(ls "$POOL/done" 2>/dev/null | wc -l)"

echo "=== health / tokens ==="
python3 - <<'PY'
import json, time
try:
    H = json.load(open("logs/hetero_health.json"))
except Exception:
    print("(health monitor not running)"); raise SystemExit
g = H.get("gpu") or {}; tok = H.get("tokens") or {}
print("cpu %.1fC  load %.2f  gpu %sC util %s%% mem %sMB power %sW sm %sMHz" % (
    H.get("cpu_temp_c") or -1, H.get("load1") or -1, g.get("temp"), g.get("util"), g.get("mem_mb"),
    g.get("power_w"), g.get("sm_mhz")))
print("throttle:", g.get("throttle"))
print("model requests %s  input %s  output %s  cache_read %s  cost $%.4f" % (
    tok.get("requests"), tok.get("input"), tok.get("output"), tok.get("cache_read"), tok.get("cost_usd") or 0))
PY

echo "=== campaigns ==="
for c in hetero_G4 hetero_S5 hetero_S6; do
    C="$ROOT/camp/$c"
    [ -d "$C" ] || { echo "$c: (not created)"; continue; }
    python3 - "$C" "$c" <<'PY'
import json, sys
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
print("%-7s v%-3s evals=%-4s used=%5.1fh last=%s%s" % (
    name, st.get("version","?"), st.get("evals","?"), float(st.get("used",0))/3600.0,
    (last.get("kind") or last.get("event") or last.get("type") or "-"),
    " DONE" if (C/"DONE").exists() else ""))
PY
    [ -f "$C/logs/drive.out" ] && echo "   $(tail -n 1 "$C/logs/drive.out" | cut -c1-180)"
done

echo "=== last health samples ==="
[ -f logs/hetero_health.csv ] && tail -n 3 logs/hetero_health.csv || echo "(no samples)"
echo "=== watchdog ==="
[ -f logs/hetero_watchdog.log ] && tail -n 4 logs/hetero_watchdog.log || echo "(not running)"
