#!/usr/bin/env python3
"""Exact Held-Karp TSP cost for small instances (n <= 17), for validating a heuristic.

  python3 data/exact_tsp.py instance.tsp [--tour out.tour]
"""
import math
import sys


def parse(path):
    xy, dim = {}, None
    sec = False
    for line in open(path, encoding="utf-8", errors="ignore"):
        s = line.strip()
        if not s:
            continue
        u = s.upper()
        if u.startswith("DIMENSION"):
            dim = int(s.split(":")[1])
        elif u.startswith("NODE_COORD_SECTION"):
            sec = True
        elif u.startswith("EOF"):
            break
        elif sec:
            p = s.split()
            if len(p) >= 3:
                xy[int(p[0])] = (float(p[1]), float(p[2]))
    return dim, [xy[i] for i in range(1, dim + 1)]


def solve(path):
    n, pts = parse(path)
    if n > 17:
        raise SystemExit("exact solver limited to n <= 17")
    d = [[int(math.floor(math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]) + 0.5))
          for j in range(n)] for i in range(n)]
    full = 1 << n
    INF = 10 ** 18
    dp = [[INF] * n for _ in range(full)]
    par = [[-1] * n for _ in range(full)]
    dp[1][0] = 0
    for mask in range(full):
        if not (mask & 1):
            continue
        row = dp[mask]
        for last in range(n):
            cur = row[last]
            if cur >= INF:
                continue
            for nxt in range(1, n):
                if mask & (1 << nxt):
                    continue
                nm = mask | (1 << nxt)
                v = cur + d[last][nxt]
                if v < dp[nm][nxt]:
                    dp[nm][nxt] = v
                    par[nm][nxt] = last
    best, last = INF, -1
    for i in range(1, n):
        v = dp[full - 1][i] + d[i][0]
        if v < best:
            best, last = v, i
    tour, mask = [], full - 1
    while last != -1:
        tour.append(last)
        p = par[mask][last]
        mask ^= 1 << last
        last = p
    tour.reverse()
    return best, tour


def main():
    a = sys.argv[1:]
    if not a:
        print("usage: exact_tsp.py instance.tsp [--tour out.tour]")
        return 2
    cost, tour = solve(a[0])
    print(cost)
    if "--tour" in a:
        out = a[a.index("--tour") + 1]
        with open(out, "w") as f:
            f.write("TYPE : TOUR\nTOUR_SECTION\n")
            f.writelines("%d\n" % (c + 1) for c in tour)
            f.write("-1\nEOF\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
