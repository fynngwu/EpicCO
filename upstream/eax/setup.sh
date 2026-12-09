#!/usr/bin/env bash
# Build the vendored GA-EAX-restart baseline and install the framework adapter.
#
#   ./setup.sh [source-tree]
#   EAX_SRC=/path/to/GA-EAX-restart ./setup.sh
#
# Source tree default: <repo>/research/refs/ga-eax-restart (not committed; Apache-2.0,
# upstream senshineL/GA-EAX-restart, Nagata & Kobayashi EAX).  The binary and the
# copied sources stay out of git.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SRC="${1:-${EAX_SRC:-$HERE/../../research/refs/ga-eax-restart}}"
[ -f "$SRC/src/main.cpp" ] || { echo "no GA-EAX-restart sources in $SRC" >&2; exit 2; }
mkdir -p "$HERE/bin"
g++ -O3 -o "$HERE/bin/eax.bin" "$SRC"/src/main.cpp "$SRC"/src/environment.cpp "$SRC"/src/cross.cpp \
    "$SRC"/src/evaluator.cpp "$SRC"/src/indi.cpp "$SRC"/src/randomize.cpp "$SRC"/src/kopt.cpp "$SRC"/src/sort.cpp
cp "$HERE/eax_cli.py" "$HERE/bin/solver"
chmod +x "$HERE/bin/solver"
cp "$SRC/LICENSE" "$HERE/LICENSE" 2>/dev/null || true
echo "built $HERE/bin/eax.bin and $HERE/bin/solver"
