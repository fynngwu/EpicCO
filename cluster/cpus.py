#!/usr/bin/env python3
"""cpus.py [session_cores=2]: split this job's CPUs into the evaluation pool and the agent session.
Prints two shell assignments: SE_SESSION_CPUS (all hardware threads of the last `session_cores` physical cores of the
job) and SE_POOL_EXCLUDE (the same list); the pool then runs one solver per remaining physical core.
With --partition THREADS [THREADS ...], print one CPU list per allocation, keeping sibling pairs together."""
import os
import sys

aff = sorted(os.sched_getaffinity(0))
phys = {}
for c in aff:
    try:
        sib = open("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list" % c).read().strip()
    except OSError:
        sib = str(c)
    phys.setdefault(sib, []).append(c)
if sys.argv[1:2] == ["--partition"]:
    widths = [int(arg) for arg in sys.argv[2:]]
    pairs = []
    for siblings, cpus in phys.items():
        if len(cpus) == 2:
            first, second = cpus
            if siblings == f"{first},{second}" or (second == first + 1 and siblings == f"{first}-{second}"):
                pairs.append(cpus)
    pairs.sort()
    if (not widths or any(width <= 0 or width % 2 for width in widths)
            or sum(widths) > 2 * len(pairs)):
        sys.exit("Requested allocations need enough complete two-thread physical cores.")
    start = 0
    for width in widths:
        end = start + width // 2
        cpus = sorted(cpu for pair in pairs[start:end] for cpu in pair)
        print(",".join(map(str, cpus)))
        start = end
    sys.exit()

k = int(sys.argv[1]) if len(sys.argv) > 1 else 2
cores = sorted(phys.values())
sess = [c for core in cores[-k:] for c in core]
lst = ",".join(str(c) for c in sess)
print('export SE_SESSION_CPUS="%s"; export SE_POOL_EXCLUDE="%s"; SE_NPHYS=%d; SE_NPOOL=%d; SE_NCPU=%d' % (
    lst, lst, len(cores), len(cores) - k, len(aff)))
