#!/usr/bin/env python3
"""Wall-clock adapter for the vendored GA-EAX-restart baseline.

The framework contract is `solver INSTANCE TOUR -t SECONDS -seed N -progress FILE`.
GA-EAX-restart stops after a CPU-second cutoff and prints its best tour only at the
end (or from its SIGTERM handler).  This adapter gives it the same wall-clock budget
as every other solver: it starts the GA with a large internal cutoff, sends SIGTERM
shortly before T(n) so the handler prints the global best, verifies the tour itself
(EUC_2D nint from the coordinates) and writes the tour plus one final progress point.

EAX has no intermediate progress channel, so its runs are valid for final-cost
comparison but are non-streaming and never used for time-to-target.
"""
import math
import os
import signal
import subprocess
import sys
import threading
import time


def parse(argv):
    inst = argv[1]
    sol = argv[2] if len(argv) > 2 and not argv[2].startswith("-") else None
    T, seed, prog = None, 1, None
    i = 3 if sol else 2
    while i < len(argv):
        a = argv[i]
        if a == "-t" and i + 1 < len(argv):
            T = float(argv[i + 1]); i += 2
        elif a == "-seed" and i + 1 < len(argv):
            seed = int(argv[i + 1]); i += 2
        elif a == "-progress" and i + 1 < len(argv):
            prog = argv[i + 1]; i += 2
        elif a in ("-k", "-starts", "-ils") and i + 1 < len(argv):
            i += 2
        else:
            i += 1
    return inst, sol, T, seed, prog


def read_instance(path):
    n, coords, sec = 0, [], False
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            u = s.upper()
            if u.startswith("DIMENSION"):
                n = int(s.split(":")[1])
            elif u.startswith("NODE_COORD_SECTION"):
                sec = True
            elif u.startswith("EOF"):
                break
            elif sec:
                q = s.split()
                if len(q) >= 3:
                    coords.append((float(q[1]), float(q[2])))
    return n, coords


def tour_cost(coords, tour):
    n = len(tour)
    return sum(int(math.floor(math.hypot(coords[tour[i] - 1][0] - coords[tour[(i + 1) % n] - 1][0],
                                         coords[tour[i] - 1][1] - coords[tour[(i + 1) % n] - 1][1]) + 0.5))
               for i in range(n))


def last_tour(lines, n):
    """The last complete `n cost` + n-city block in the output."""
    for j in range(len(lines) - 2, -1, -1):
        head = lines[j].split()
        body = lines[j + 1].split()
        if len(head) == 2 and len(body) == n:
            try:
                if int(head[0]) != n:
                    continue
                tour = [int(x) for x in body]
            except ValueError:
                continue
            if sorted(tour) == list(range(1, n + 1)):
                return tour
    return None


def main():
    inst, sol, T, seed, prog = parse(sys.argv)
    if not sol or T is None:
        sys.stderr.write("usage: solver <instance> <solution> -t <seconds> -seed <int> [-progress <file>]\n")
        return 2
    here = os.path.dirname(os.path.abspath(__file__))
    eax = os.path.join(here, "eax.bin")
    n, coords = read_instance(inst)
    t0 = time.monotonic()
    lines = []
    p = subprocess.Popen([eax, inst, "100", "30", "-1", str(int(T) + 1000), str(seed)],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)

    def pump():
        for line in p.stdout:
            lines.append(line.rstrip("\n"))

    th = threading.Thread(target=pump, daemon=True)
    th.start()
    time.sleep(max(0.0, T - 0.25))
    if p.poll() is None:
        try:
            p.send_signal(signal.SIGTERM)
        except OSError:
            pass
    try:
        p.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        p.kill()
    th.join(timeout=1.0)
    tour = last_tour(lines, n)
    if tour is None:
        sys.stderr.write("EAX wrote no complete tour\n")
        return 4
    cost = tour_cost(coords, tour)
    with open(sol, "w") as f:
        f.write("NAME : %s\nTYPE : TOUR\nDIMENSION : %d\nTOUR_SECTION\n" % (os.path.basename(inst), n))
        f.write("\n".join(str(c) for c in tour))
        f.write("\n-1\nEOF\n")
    if prog:
        with open(prog, "a") as f:
            f.write("%.3f;%d;%d\n" % (time.monotonic() - t0, cost, cost))
    return 0


if __name__ == "__main__":
    sys.exit(main())
