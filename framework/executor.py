#!/usr/bin/env python3
"""The single executor used by every TSP run: probe, eval, calibration, baseline, final test.

One implementation decides what a valid run is.  A run is valid only when
  * the solver process exited with code 0 and was not killed by the timeout;
  * its wall clock (monotonic, process start to exit) is within T + tol;
  * the tour file is a valid permutation and the cost is recomputed here;
  * the anytime progress file exists, is monotone, is best-so-far and ends at
    the verified cost.

Scheduling is the caller's: the pool service passes one job at a time to
`run_local`, the finalizer and calibration use `run_local` in a thread pool.
CPU affinity, thread environment and GPU visibility are applied here so that
every caller gets identical semantics.
"""
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

GRACE = 3.0          # process start/exit and verifier scheduling; never search time
TOL = 0.5
SKIP = {"build", "bin", "obj", "target", "__pycache__", ".git"}


def physical_cores():
    """One thread per physical core, in affinity order (SMT siblings collapsed)."""
    seen = {}
    for c in sorted(os.sched_getaffinity(0)):
        try:
            sib = open("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list" % c).read().strip()
        except OSError:
            sib = str(c)
        seen.setdefault(sib, c)
    return sorted(seen.values())


def progress_check(sol_path, verified):
    """Validate the anytime progress against the independently verified final tour."""
    p = sol_path + ".PG.csv"
    if not os.path.exists(p):
        return {"ok": False, "points": 0, "first_t": None, "last_t": None, "streaming": False,
                "curve": [], "msg": "no progress file"}
    pts = []
    try:
        with open(p, encoding="utf-8", errors="ignore") as f:
            for line in f:
                q = line.strip().split(";")
                if len(q) >= 2:
                    try:
                        pts.append((float(q[0]), float(q[1])))
                    except ValueError:
                        continue
    except OSError as ex:
        return {"ok": False, "points": 0, "first_t": None, "last_t": None, "streaming": False,
                "curve": [], "msg": repr(ex)}
    if not pts:
        return {"ok": False, "points": 0, "first_t": None, "last_t": None, "streaming": False,
                "curve": [], "msg": "empty progress file"}
    if any(pts[i][0] < pts[i - 1][0] - 1e-9 for i in range(1, len(pts))):
        return {"ok": False, "points": len(pts), "first_t": pts[0][0], "last_t": pts[-1][0],
                "streaming": len(pts) > 1, "curve": [], "msg": "progress times are not monotone"}
    if any(c < 0 for _, c in pts):
        return {"ok": False, "points": len(pts), "first_t": pts[0][0], "last_t": pts[-1][0],
                "streaming": len(pts) > 1, "curve": [], "msg": "negative cost"}
    if any(pts[i][1] > pts[i - 1][1] + 1e-9 for i in range(1, len(pts))):
        return {"ok": False, "points": len(pts), "first_t": pts[0][0], "last_t": pts[-1][0],
                "streaming": len(pts) > 1, "curve": [], "msg": "cost is not best-so-far"}
    if verified.get("ok") and verified.get("cost") is not None:
        if abs(pts[-1][1] - float(verified["cost"])) > 1e-6:
            return {"ok": False, "points": len(pts), "first_t": pts[0][0], "last_t": pts[-1][0],
                    "streaming": len(pts) > 1, "curve": [],
                    "msg": "last progress cost %.6f != verified cost %s" % (pts[-1][1], verified["cost"])}
    step = max(1, len(pts) // 2000)
    curve = [[round(t, 4), c] for t, c in pts[::step]]
    if curve[-1][0] != pts[-1][0]:
        curve.append([round(pts[-1][0], 4), pts[-1][1]])
    return {"ok": True, "points": len(pts), "first_t": pts[0][0], "last_t": pts[-1][0],
            "streaming": len(pts) > 1 and pts[0][0] < max(1.0, pts[-1][0] - 0.05),
            "curve": curve, "msg": ""}


def assess(problem, inst_path, sol_path, T, *, rc, timed_out, elapsed, error=None,
           tol=TOL, cpu_s=None, cpus=1, gpu=0, want_progress=True, opts=None, rc_strict=True):
    """Turn a finished process into one record; the only place validity is decided."""
    v = problem.verify(inst_path, str(sol_path), opts)
    ok = bool(v["ok"]) and (rc == 0 or not rc_strict) and not timed_out and elapsed <= T + tol
    msg = v.get("msg", "")
    if error:
        ok, msg = False, "pool: %s" % error
    elif rc != 0 and rc_strict:
        ok = False
        msg = ("timed out after %.1fs" % elapsed) if timed_out else ("exit code %s" % rc)
    elif not v["ok"]:
        ok = False
    elif elapsed > T + tol:
        ok = False
        msg = "time limit exceeded (%.2fs > %.2fs)" % (elapsed, T + tol)
    prog = progress_check(str(sol_path), v)
    if ok and want_progress and getattr(problem, "PROGRESS_REQUIRED", False) and not prog["ok"]:
        ok, msg = False, "invalid anytime progress: " + prog["msg"]
    if ok and cpu_s is not None:
        if cpus > 1:
            limit = 1.15 * cpus * elapsed + 2.0
        elif gpu:
            limit = 1.25 * elapsed + 2.0
        else:
            limit = 1.03 * elapsed + 2.0
        if cpu_s > limit:
            ok, msg = False, "used more CPU time than its %d-core budget (CPU time %.1fs in %.1fs of wall clock)" % (
                cpus, cpu_s, elapsed)
    return {"ok": ok, "cost": v["cost"] if ok else None, "msg": msg, "rc": rc,
            "timed_out": timed_out, "elapsed": round(elapsed, 3), "cpu_s": cpu_s, "cpus": cpus, "gpu": gpu,
            "progress_ok": prog["ok"], "progress_points": prog["points"],
            "progress_first_t": prog["first_t"], "progress_last_t": prog["last_t"],
            "progress_streaming": prog["streaming"], "progress_msg": prog["msg"], "progress": prog["curve"]}


def _run_cmd(cmd, cwd, env, timeout, cores, out_path):
    """Run one process, returning (rc, timed_out, elapsed, cpu_s, peak_kb)."""
    pre = (lambda cs=tuple(cores): os.sched_setaffinity(0, set(cs))) if cores else None
    # /usr/bin/time gives per-child CPU seconds and peak RSS; rc is the solver's own.
    tf = Path(str(out_path) + ".time")
    if os.path.exists("/usr/bin/time"):
        cmd = ["/usr/bin/time", "-o", str(tf), "-f", "%e %U %S %M"] + cmd
    t0 = time.monotonic()
    try:
        r = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
                           timeout=timeout, preexec_fn=pre)
        rc, timed_out = r.returncode, False
        out = (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired as ex:
        rc, timed_out = -1, True
        out = ((ex.stdout or b"").decode("utf-8", "ignore") if isinstance(ex.stdout, bytes) else (ex.stdout or "")) + \
              ((ex.stderr or b"").decode("utf-8", "ignore") if isinstance(ex.stderr, bytes) else (ex.stderr or ""))
    el = time.monotonic() - t0
    try:
        Path(str(out_path) + ".log").write_text(out[-20000:])
    except OSError:
        pass
    cpu_s = peak = None
    try:
        parts = tf.read_text().split()
        if len(parts) >= 4:
            cpu_s, peak = round(float(parts[1]) + float(parts[2]), 3), int(parts[3])
    except (OSError, ValueError, IndexError):
        pass
    return rc, timed_out, el, cpu_s, peak


def run_local(problem, bindir, inst_path, outdir, seed, *, T=None, opts=None, cpus=1, gpu=None,
              cores=None, env_extra=None, grace=GRACE, tol=TOL, tag=None):
    """Build the canonical command, run it once under the budget and assess it."""
    opts = opts or {}
    bindir = Path(bindir).resolve()
    inst_path = Path(inst_path).resolve()
    outdir = Path(outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    n = problem.size(str(inst_path))
    T = float(T if T is not None else problem.time_limit(n))
    name = "%s__s%s" % (Path(inst_path).stem, seed)
    sol = outdir / (name + ".sol")
    for stale in (sol, Path(str(sol) + ".PG.csv"), Path(str(sol) + ".time")):
        try:
            stale.unlink()
        except OSError:
            pass
    cmd = problem.run_cmd(str(bindir), str(inst_path), str(sol), T, seed, opts)
    env = dict(os.environ)
    if gpu is not None:
        env["CUDA_VISIBLE_DEVICES"] = str(gpu)
    if cpus:
        env["OMP_NUM_THREADS"] = str(int(cpus))
        env["TSP_THREADS"] = str(int(cpus))
    if env_extra:
        env.update(env_extra)
    rc, timed_out, el, cpu_s, peak = _run_cmd(cmd, outdir, env, T + grace, cores, sol)
    rec = assess(problem, str(inst_path), str(sol), T, rc=rc, timed_out=timed_out, elapsed=el,
                 tol=tol, cpu_s=cpu_s, cpus=cpus, gpu=1 if gpu is not None else 0)
    rec.update({"instance": Path(inst_path).stem, "size": n, "seed": seed, "T": T,
                "inst_path": str(inst_path),
                "sol": str(sol), "progress_path": str(sol) + ".PG.csv", "peak_kb": peak, "tag": tag})
    return rec


def run_many(problem, jobs, workers, *, tag=None):
    """jobs: dicts with bindir, inst_path, outdir, seed, and optional T/opts/cpus/gpu/cores/env."""
    def one(j):
        j = dict(j)
        j.setdefault("tag", tag)
        return run_local(problem, **j)
    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex:
        return list(ex.map(one, jobs))


def build_tree(problem, tree, dest, toolbin=None, timeout=1200, env_extra=None, check=None):
    """Copy a version tree and build it; returns (solver_path or None, message).

    `check(src_dir)` may reject a source tree before the build (e.g. a one-core
    task whose sources spawn threads); it returns an error string or None.
    """
    import shutil
    dest = Path(dest)
    solver = dest / "bin" / "solver"
    if (dest / "bin" / "OK").exists() and solver.exists():
        return str(solver), ""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(tree, dest / "src", ignore=shutil.ignore_patterns(*SKIP, ".*"), symlinks=False)
    (dest / "bin").mkdir(parents=True, exist_ok=True)
    if check:
        bad = check(dest / "src")
        if bad:
            return None, bad
    env = dict(os.environ)
    if toolbin:
        env["PATH"] = toolbin + ":" + env.get("PATH", "")
    if env_extra:
        env.update(env_extra)
    try:
        r = subprocess.run(["bash", "-c", problem.BUILD, "build", str(dest / "bin")],
                           cwd=str(dest / "src"), env=env, capture_output=True, text=True, timeout=timeout)
        out, rc = (r.stdout + r.stderr)[-6000:], r.returncode
    except subprocess.TimeoutExpired:
        out, rc = "build timed out", 1
    if rc != 0 or not solver.exists():
        return None, out
    (dest / "bin" / "OK").write_text(out)
    return str(solver), out
