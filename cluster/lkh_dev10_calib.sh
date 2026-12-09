#!/usr/bin/env bash
# Calibrate LKH on the frozen dev10 set at the unified budget T(n)=0.4n.
# Four seeds run in parallel, each pinned to one physical core.
#   bash cluster/lkh_dev10_calib.sh <repo-dir> <solver> <out-dir>
set -u
REPO="${1:?repo dir}"
SOLVER="${2:?solver binary}"
OUT="${3:?out dir}"
SEEDS="${SEEDS:-1 2 3 4}"
rm -rf "$OUT"
mkdir -p "$OUT"
cd "$REPO" || exit 1

one_seed() {
  local s="$1" core="$2"
  local f b T rc
  for f in data/tsp/dev10/*.tsp; do
    b=$(basename "$f" .tsp)
    T=$(awk '/^DIMENSION/{printf "%.2f", $3*0.4; exit}' "$f")
    taskset -c "$core" "$SOLVER" "$f" "$OUT/${b}_s${s}.sol" -t "$T" -seed "$s" \
      -progress "$OUT/${b}_s${s}.PG.csv" > "$OUT/${b}_s${s}.log" 2>&1
    rc=$?
    echo "$(date +%T) seed=$s inst=$b T=$T rc=$rc"
  done
}

pids=()
i=0
for s in $SEEDS; do
  one_seed "$s" "$i" &
  pids+=($!)
  i=$((i + 1))
done
for p in "${pids[@]}"; do wait "$p"; done
echo ALL_DONE
