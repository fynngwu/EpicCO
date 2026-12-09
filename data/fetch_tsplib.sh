#!/usr/bin/env bash
# Fetch the standard TSPLIB95 symmetric TSP instances used for final testing.
# Third-party benchmark files are NOT committed to this repository; they are
# downloaded into data/tsp/tsplib/ on the evaluation machine.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
DEST="${1:-$ROOT/data/tsp/tsplib}"
BASE="http://comopt.ifi.uni-heidelberg.de/software/TSPLIB95/tsp"
NAMES="eil51 berlin52 kroA100 ch150 tsp225 a280 pr439 pcb442 u574 rat783 pr1002 u1060 vm1084 pcb1173 d1291 rl1323 fl1577 u1817 rl1889 pr2392"
mkdir -p "$DEST"
for n in $NAMES; do
    if [ -s "$DEST/$n.tsp" ]; then
        continue
    fi
    echo "fetch $n"
    curl -fsSL --retry 3 --connect-timeout 20 "$BASE/$n.tsp.gz" | gunzip > "$DEST/$n.tsp"
done
( cd "$DEST" && sha256sum *.tsp > SHA256SUMS )
echo "TSPLIB instances in $DEST"
