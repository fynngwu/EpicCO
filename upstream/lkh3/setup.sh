#!/usr/bin/env bash
# Assemble upstream/lkh3/src from an LKH-3 source tree plus this adapter.
#
#   ./setup.sh /path/to/LKH-3.0.6     # a tree with SRC/*.c and SRC/INCLUDE/*.h
#   LKH3_SRC=/path/to/LKH-3 ./setup.sh
#
# The official LKH-3 licence is research-use-only, so the third-party sources
# are not kept in this repository; src/ is generated and ignored by git.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SRC="${1:-${LKH3_SRC:-}}"
[ -n "$SRC" ] || { echo "usage: $0 <LKH-3 source tree>  (or set LKH3_SRC)" >&2; exit 2; }
[ -d "$SRC/SRC" ] || { echo "no SRC/ directory in $SRC" >&2; exit 2; }

rm -rf "$HERE/src"
mkdir -p "$HERE/src"
cp "$SRC"/SRC/*.c "$HERE/src/"
cp -r "$SRC"/SRC/INCLUDE "$HERE/src/INCLUDE"
cp "$HERE"/adapter/epicco_cli.c "$HERE"/adapter/Makefile.epicco "$HERE/src/"
[ -f "$SRC/README.md" ] && cp "$SRC/README.md" "$HERE/src/LKH-README.md" || true
[ -f "$SRC/README.txt" ] && cp "$SRC/README.txt" "$HERE/src/LKH-README.txt" || true
echo "wrote $HERE/src ($(ls "$HERE"/src/*.c | wc -l) C files)"
