#!/usr/bin/env bash
# Assemble (or refresh) upstream/lkh3/src: LKH-3 sources + the EpicCO adapter.
#
#   ./setup.sh /path/to/LKH-3.0.6     # a tree with SRC/*.c and SRC/INCLUDE/*.h
#   LKH3_SRC=/path/to/LKH-3 ./setup.sh
#   ./setup.sh                        # refresh the adapter and patches in an existing src/
#
# The official LKH-3 licence is research-use-only, so the third-party sources
# are not kept in this repository; src/ is generated and ignored by git.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SRC="${1:-${LKH3_SRC:-}}"

if [ -n "$SRC" ]; then
  [ -d "$SRC/SRC" ] || { echo "no SRC/ directory in $SRC" >&2; exit 2; }
  rm -rf "$HERE/src"
  mkdir -p "$HERE/src"
  cp "$SRC"/SRC/*.c "$HERE/src/"
  cp -r "$SRC"/SRC/INCLUDE "$HERE/src/INCLUDE"
  [ -f "$SRC/README.md" ] && cp "$SRC/README.md" "$HERE/src/LKH-README.md" || true
  [ -f "$SRC/README.txt" ] && cp "$SRC/README.txt" "$HERE/src/LKH-README.txt" || true
elif ! ls "$HERE"/src/*.c >/dev/null 2>&1; then
  echo "usage: $0 <LKH-3 source tree>  (or set LKH3_SRC; or run once with one to create src/)" >&2
  exit 2
fi

cp "$HERE"/adapter/epicco_cli.c "$HERE"/adapter/Makefile.epicco "$HERE/src/"
echo "wrote $HERE/src ($(ls "$HERE"/src/*.c | wc -l) C files)"

# LKH's own TIME_LIMIT is measured with getrusage() user CPU time, while the
# framework budget T(n)=0.4n is wall clock.  Under any CPU contention the two
# diverge and the run overshoots its budget.  Make GetTime() a monotonic wall
# clock so LKH stops inside the same budget every other solver uses.
python3 - "$HERE/src/GetTime.c" <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
old = """    struct rusage ru;
    getrusage(RUSAGE_SELF, &ru);
    return ru.ru_utime.tv_sec + ru.ru_utime.tv_usec / 1000000.0;"""
new = """    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double) ts.tv_sec + 1e-9 * (double) ts.tv_nsec;"""
if old in s:
    s = s.replace(old, new).replace("#include <sys/time.h>", "#include <time.h>\n#include <sys/time.h>")
    open(p, "w").write(s)
    print("GetTime.c: wall-clock time limit")
PY

# Streaming progress without threads (the judge's one-core rule forbids them):
# insert a call to the adapter's EpiccoProgress() after every tour write, and
# write the current best tour at the end of every trial.  The latter makes the
# tour file reflect the best tour at each trial boundary, so the adapter's
# deadline snapshot is the true best at T even on instances where LKH improves
# only in the last trial (s500 writes its first tour after 200 s otherwise).
python3 - "$HERE/src/LKHmain.c" <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
changed = False
if "EpiccoProgress" not in s:
    s = s.replace('#include "LKH.h"', '#include "LKH.h"\n\nextern void EpiccoProgress(void);', 1)
    s = s.replace('WriteTour(TourFileName, BestTour, BestCost);',
                  'WriteTour(TourFileName, BestTour, BestCost);\n        EpiccoProgress();')
    changed = True
if "epicco: every trial" not in s and "        OldOptimum = Optimum;" in s:
    s = s.replace("        OldOptimum = Optimum;",
                  "        if (BestCost < PLUS_INFINITY) {   /* epicco: every trial */\n"
                  "            WriteTour(TourFileName, BestTour, BestCost);\n"
                  "            EpiccoProgress();\n"
                  "        }\n"
                  "        OldOptimum = Optimum;", 1)
    changed = True
if changed:
    open(p, "w").write(s)
    print("LKHmain.c: progress hooks")
PY
