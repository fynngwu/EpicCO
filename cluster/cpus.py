#!/usr/bin/env python3
"""cpus.py [session_cores=2]: split this job's CPUs into the evaluation pool and the agent session.
Prints two shell assignments: SE_SESSION_CPUS (all hardware threads of the last `session_cores` physical cores of the
job) and SE_POOL_EXCLUDE (the same list); the pool then runs one solver per remaining physical core."""
import os
import sys

mode = sys.argv[1] if len(sys.argv) > 1 else "cores"
k = int(sys.argv[2]) if len(sys.argv) > 2 else (2 if mode != "smt" else 3)
aff = sorted(os.sched_getaffinity(0))
phys = {}
for c in aff:
    try:
        sib = open("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list" % c).read().strip()
    except OSError:
        sib = str(c)
    phys.setdefault(sib, []).append(c)
cores = sorted(phys.values())
if mode == "smt" and len(cores) >= k and all(len(core) >= 2 for core in cores[:k]):
    # One SMT sibling per session, the other thread of every physical core stays in the pool.
    # The agents mostly wait on the model; nice(19) keeps their compiles behind timed runs.
    sess = [max(core) for core in cores[:k]]
    excl = sess
    npool = len(cores)
else:
    sess = [c for core in cores[-k:] for c in core]
    excl = sess
    npool = len(cores) - k
lst = ",".join(str(c) for c in sess)
ex = ",".join(str(c) for c in excl)
print('export SE_SESSION_CPUS="%s"; export SE_POOL_EXCLUDE="%s"; SE_NPHYS=%d; SE_NPOOL=%d; SE_NCPU=%d' % (
    lst, ex, len(cores), npool, len(aff)))
