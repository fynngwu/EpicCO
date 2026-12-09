"""Shared wall-clock execution, verified progress and paired selection for TSP."""

import json
import math
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from statistics import mean, median

PROTOCOL = "tsp-wall-v1"
POLL_SECONDS = 0.05
MAX_TOUR_BYTES = 1024 * 1024


def _manifest(tour):
    return Path(str(tour) + ".wall.json")


def _publish(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".tsp-publish-", delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(data)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def job_options(command, tour, budget):
    """Keep queue wait, compilation and supervisor startup outside the solver clock."""
    return {
        "cmd": [sys.executable, str(Path(__file__).resolve()), str(budget), str(tour), *command],
        "timeout": budget + 10,  # supervisor failure watchdog; the solver deadline is budget
    }


def _signature(info):
    return (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _observe(tour, previous):
    try:
        fd = os.open(tour, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            signature = _signature(before)
            if signature == previous or not stat.S_ISREG(before.st_mode) or before.st_size > MAX_TOUR_BYTES:
                return previous, None
            data = stream.read(MAX_TOUR_BYTES + 1)
            if len(data) != before.st_size or signature != _signature(os.fstat(stream.fileno())):
                return previous, None
            return signature, data
    except OSError:
        return previous, None


def supervise(budget, tour, command):
    """Run inside the Pool's pinned slot and sample actual tour bytes before the deadline."""
    if not math.isfinite(budget) or budget <= 0:
        raise ValueError("expected a finite, positive solver budget")
    tour = tour.absolute()
    tour.unlink(missing_ok=True)
    _manifest(tour).unlink(missing_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix=".tsp-tours-", dir=tour.parent))
    snapshots = []
    previous = None
    limited = threading.Event()
    started = time.monotonic()
    deadline = started + budget
    with subprocess.Popen(command, stdin=subprocess.DEVNULL) as solver:
        def expire():
            if solver.poll() is None:
                limited.set()
                solver.kill()

        timer = threading.Timer(max(0, deadline - time.monotonic()), expire)
        timer.start()
        ended = None
        try:
            while True:
                rc = solver.poll()
                if rc is not None:
                    ended = time.monotonic()
                if time.monotonic() <= deadline:
                    previous, data = _observe(tour, previous)
                    observed = time.monotonic()
                    if data is not None and observed <= deadline:
                        path = evidence / ("%06d.tour" % len(snapshots))
                        path.write_bytes(data)
                        snapshots.append([min(observed - started, budget), str(path)])
                if rc is not None:
                    break
                if time.monotonic() >= deadline:
                    expire()
                    break
                try:
                    solver.wait(timeout=min(POLL_SECONDS, max(0, deadline - time.monotonic())))
                except subprocess.TimeoutExpired:
                    pass
            rc = solver.wait()
            if ended is None:
                ended = time.monotonic()
        finally:
            timer.cancel()
            timer.join()
    report = {"protocol": PROTOCOL, "budget": budget, "rc": rc, "deadline_hit": limited.is_set(),
              "elapsed": budget if limited.is_set() else min(ended - started, budget),
              "observed_exit_s": ended - started, "snapshots": snapshots}
    _publish(_manifest(tour), json.dumps(report).encode())


def verified_result(plugin, instance, tour, opts, budget, worker):
    """Use the supervisor's clock and independently check every sampled tour."""
    fallback = {"protocol": PROTOCOL, "ok": False, "cost": None, "trace": [],
                "elapsed": worker["elapsed"], "deadline_hit": False, "rc": worker["rc"]}
    if worker["rc"] != 0 or worker["timed_out"]:
        return {**fallback, "msg": worker.get("error") or "wall-clock supervisor failed"}
    try:
        report = json.loads(_manifest(tour).read_text())
        if report["protocol"] != PROTOCOL or report["budget"] != budget:
            raise ValueError("wrong timing protocol or budget")
        best, trace = None, []
        for elapsed, path in report["snapshots"]:
            if not 0 <= elapsed <= budget:
                raise ValueError("snapshot is outside the budget")
            checked = plugin.verify(instance, path, opts)
            if checked["ok"] and (not trace or checked["cost"] < trace[-1][1]):
                best = path
                trace.append([elapsed, checked["cost"]])
        if best is not None:
            _publish(tour, Path(best).read_bytes())
    except (OSError, KeyError, ValueError, TypeError) as exc:
        return {**fallback, "msg": f"invalid timing evidence: {exc}"}
    result = {key: report[key] for key in ("protocol", "deadline_hit", "rc", "elapsed", "observed_exit_s")}
    ok = best is not None and (result["rc"] == 0 or result["deadline_hit"])
    reason = ("no valid tour observed before the deadline" if best is None else
              f"solver exited with rc={result['rc']}")
    return {**result, "ok": ok, "cost": trace[-1][1] if ok else None, "trace": trace,
            "msg": "" if ok else reason}


def _sign_p(wins, count):
    return sum(math.comb(count, i) for i in range(wins, count + 1)) / (2 ** count)


def time_to_target(record, target):
    if not record or not record.get("ok") or target is None:
        return None
    return next((t for t, cost in record["trace"] if cost <= target), None)


def compare(items, candidate, committed):
    """Treat each instance as one vote after paired measurements on at least three seeds."""
    quality, speed = {}, {}
    noninferior = complete = reached = True
    for key, name, _, _, seed, _, group in items:
        if group != "train":
            continue
        q = quality.setdefault(name, {})
        s = speed.setdefault(name, {})
        a, b = candidate.get(key, {}), committed.get(key, {})
        if not a.get("ok") or not b.get("ok") or a.get("protocol") != PROTOCOL or b.get("protocol") != PROTOCOL:
            complete = False
            continue
        target = b["cost"]
        q[seed] = 100 * (a["cost"] - target) / max(1, target)
        noninferior &= a["cost"] <= target
        old = time_to_target(b, target)
        new = time_to_target(a, target)
        if old is None or new is None:
            reached = False
            continue
        s[seed] = old - new >= max(2 * POLL_SECONDS, 0.05 * old)
    count = len(quality)
    complete &= count >= 8 and all(len(rows) >= 3 for rows in quality.values())
    quality_wins = sum(bool(rows) and median(rows.values()) < 0 for rows in quality.values())
    speed_wins = sum(len(rows) >= 3 and sum(rows.values()) > len(rows) / 2 for rows in speed.values())
    quality_p, speed_p = _sign_p(quality_wins, count), _sign_p(speed_wins, count)
    quality_pass = complete and quality_p <= 0.025 and mean(mean(row.values()) for row in quality.values()) < 0
    speed_pass = complete and noninferior and reached and speed_p <= 0.025
    detail = (f"paired wall-clock gate on {count} instances: quality wins {quality_wins} (p={quality_p:.4g}), "
              f"speed wins {speed_wins} (p={speed_p:.4g}), complete paired seeds={complete}, "
              f"no final cost regression={noninferior}, common targets reached={reached}")
    return {"kind": PROTOCOL, "quality": quality_pass, "speed": speed_pass, "detail": detail}


if __name__ == "__main__":
    supervise(float(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:])
