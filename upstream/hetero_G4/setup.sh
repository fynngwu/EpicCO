#!/usr/bin/env bash
# Assemble the G4 starting tree: a verified LKH-3 CPU solver plus the fixed CUDA
# ILS sources under gpu_ref/.
#
#   ./setup.sh /path/to/LKH-3.0.6     # a tree with SRC/*.c and SRC/INCLUDE/*.h
#   LKH3_SRC=/path/to/LKH-3 ./setup.sh
#
# The LKH-3 sources are research-use-only and the GPU reference is a copy of
# upstream/tsp_gpu, so both generated directories are ignored by git.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
LKH3="$(cd "$HERE/../lkh3" && pwd -P)"
GPU="$(cd "$HERE/../tsp_gpu" && pwd -P)"

if [ -d "$LKH3/src" ] && ls "$LKH3"/src/*.c >/dev/null 2>&1; then
  rm -rf "$HERE/src"
  cp -r "$LKH3/src" "$HERE/src"
else
  rm -rf "$HERE/src"
  bash "$LKH3/setup.sh" "$@"
  cp -r "$LKH3/src" "$HERE/src"
fi

rm -rf "$HERE/gpu_ref"
mkdir -p "$HERE/gpu_ref"
cp "$GPU"/src/* "$HERE/gpu_ref/"
cp "$GPU"/README.md "$HERE/gpu_ref/README.md"
cp "$GPU"/LICENSE "$HERE/LICENSE"
find "$HERE/src" -name '*.o' -delete
echo "assembled $HERE: LKH src ($(ls "$HERE"/src/*.c | wc -l) C files), gpu_ref ($(ls "$HERE"/gpu_ref | wc -l) files)"
