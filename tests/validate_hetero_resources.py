#!/usr/bin/env python3
"""Validate the heterogeneous resource scheduler on the real machine.

Checks, with a real pool and a real CUDA device:
  1. a 4-core job is pinned to exactly 4 distinct physical cores and sees TSP_THREADS=4;
  2. a 1-core job sees exactly one core;
  3. two GPU jobs never overlap in time (exclusive device);
  4. a 4-core CPU job and a GPU job can run at the same time on disjoint cores;
  5. the pool's nvidia-smi sampling records real GPU utilisation (>0) for a CUDA job.

Run: python3 tests/validate_hetero_resources.py
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "results" / "hetero_validation"
POOL = WORK / "pool"
PROBE = WORK / "hetero_probe"


def build_probe():
    WORK.mkdir(parents=True, exist_ok=True)
    nvcc = shutil.which("nvcc")
    if not nvcc:
        raise SystemExit("nvcc not found")
    cmd = [nvcc, "-O3", "-Xcompiler", "-fopenmp", "-arch=sm_89", "-o", str(PROBE),
           str(ROOT / "tests" / "hetero_probe.cu")]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise SystemExit("probe build failed:\n" + r.stdout + r.stderr)


def pool_slots():
    sys.path.insert(0, str(ROOT / "framework"))
    import pool
    old = os.environ.pop("SE_POOL_EXCLUDE", None)
    slots = pool.phys_slots()
    if old is not None:
        os.environ["SE_POOL_EXCLUDE"] = old
    return slots


def phys_groups():
    groups = {}
    for c in sorted(os.sched_getaffinity(0)):
        try:
            sib = open("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list" % c).read().strip()
        except OSError:
            sib = str(c)
        groups.setdefault(sib, []).append(c)
    return list(groups.values())


def submit_cmd(jid, cmd, timeout, tag, cpus=1, gpu=0):
    out = WORK / (jid + ".out")
    job = {"cmd": cmd, "cwd": str(WORK), "timeout": timeout,
           "stdout": str(out), "cpus": cpus, "gpu": 1 if gpu else 0, "tag": tag}
    (POOL / "queue").mkdir(parents=True, exist_ok=True)
    (POOL / "queue" / (jid + ".json")).write_text(json.dumps(job))


def submit(jid, cpus, gpu, seconds, tag):
    submit_cmd(jid, [str(PROBE), str(seconds)], 120, tag, cpus=cpus, gpu=gpu)


def wait(jids, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if all((POOL / "done" / (j + ".json")).exists() for j in jids):
            return {j: json.loads((POOL / "done" / (j + ".json")).read_text()) for j in jids}
        time.sleep(0.5)
    raise SystemExit("timeout waiting for %s" % jids)


def overlap(a, b):
    return a["start"] < b["start"] + b["elapsed"] and b["start"] < a["start"] + a["elapsed"]


def main():
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    build_probe()
    slots = pool_slots()
    groups = phys_groups()[:5]
    keep_threads = {c for g in groups for c in g}
    excl = [c for c in sorted(os.sched_getaffinity(0)) if c not in keep_threads]
    env = dict(os.environ)
    env.update({"SE_POOL_EXCLUDE": ",".join(str(c) for c in excl), "SE_GPU_IDS": "0",
                "SE_GPU_SHARE": "1", "PYTHONUNBUFFERED": "1"})
    pool_proc = subprocess.Popen([sys.executable, "-u", str(ROOT / "framework" / "pool.py"), str(POOL)],
                                 env=env, stdout=open(WORK / "pool.log", "wb"),
                                 stderr=subprocess.STDOUT, start_new_session=True)
    try:
        for _ in range(40):
            if (POOL / "pool.hb").exists():
                break
            time.sleep(0.25)
        # cpu4 and gpu1a must run together (5 slots: 4 + 1); gpu1b must wait for gpu1a.
        submit("cpu4", 4, 0, 2, "cpu")
        submit("gpu1a", 1, 1, 4, "gpu")
        submit("gpu1b", 1, 1, 1, "gpu")
        res = wait(["cpu4", "gpu1a", "gpu1b"])
        time.sleep(1)
        out = {j: (WORK / (j + ".out")).read_text().strip() for j in res}
        checks = []

        def check(name, ok, detail=""):
            checks.append((name, bool(ok), detail))

        check("cpu4 affinity = 4 cores", out["cpu4"].startswith("affinity_cpus=4 "), out["cpu4"].splitlines()[0])
        check("cpu4 OMP threads = 4", "omp_threads=4" in out["cpu4"].splitlines()[0], out["cpu4"].splitlines()[0])
        check("cpu4 job got 4 distinct cores", len(set(res["cpu4"]["cpus"])) == 4, str(res["cpu4"]["cpus"]))
        check("cpu1 job got 1 core", len(set(res["gpu1a"]["cpus"])) == 1, str(res["gpu1a"]["cpus"]))
        check("cpu4 and gpu1a overlap in time", overlap(res["cpu4"], res["gpu1a"]),
              "cpu4 %s..%s gpu1a %s..%s" % (res["cpu4"]["start"], res["cpu4"]["start"] + res["cpu4"]["elapsed"],
                                            res["gpu1a"]["start"], res["gpu1a"]["start"] + res["gpu1a"]["elapsed"]))
        check("their cores are disjoint", not (set(res["cpu4"]["cpus"]) & set(res["gpu1a"]["cpus"])),
              str((res["cpu4"]["cpus"], res["gpu1a"]["cpus"])))
        check("two GPU jobs do not overlap", not overlap(res["gpu1a"], res["gpu1b"]),
              "a %s..%s b %s..%s" % (res["gpu1a"]["start"], res["gpu1a"]["start"] + res["gpu1a"]["elapsed"],
                                     res["gpu1b"]["start"], res["gpu1b"]["start"] + res["gpu1b"]["elapsed"]))
        check("GPU job sees a device", "device=" in out["gpu1a"] and "device=-1" not in out["gpu1a"],
              out["gpu1a"].splitlines()[0])
        check("GPU utilisation sampled > 0", (res["gpu1a"].get("gpu_util_max") or 0) > 0,
              "max=%s mean=%s" % (res["gpu1a"].get("gpu_util_max"), res["gpu1a"].get("gpu_util_mean")))

        # Timeout and failure recovery: an over-budget job is killed and recorded, a failing job is
        # recorded with its exit code, and the pool keeps serving the queue afterwards.
        submit_cmd("timeout", ["sleep", "5"], 1, "timeout", cpus=1)
        submit_cmd("fail", ["sh", "-c", "exit 7"], 10, "fail", cpus=1)
        submit("after", 1, 0, 1, "cpu")
        res2 = wait(["timeout", "fail", "after"])
        out2 = {j: (WORK / (j + ".out")).read_text().strip() for j in res2}
        check("timeout job is marked timed_out", res2["timeout"].get("timed_out") is True,
              "rc=%s elapsed=%.2f" % (res2["timeout"].get("rc"), res2["timeout"]["elapsed"]))
        check("timeout job stops near its limit", res2["timeout"]["elapsed"] < 3.0,
              "elapsed=%.2f" % res2["timeout"]["elapsed"])
        check("failed job returns rc=7", res2["fail"].get("rc") == 7, "rc=%s" % res2["fail"].get("rc"))
        check("pool still runs jobs after a failure", out2["after"].startswith("affinity_cpus=1 "),
              out2["after"].splitlines()[0])

        # GPU-4: four cores plus the exclusive device, alongside a one-core job.
        submit("gpu4", 4, 1, 3, "gpu")
        submit("cpu1b", 1, 0, 1, "cpu")
        res3 = wait(["gpu4", "cpu1b"])
        out3 = {j: (WORK / (j + ".out")).read_text().strip() for j in res3}
        check("gpu4 affinity = 4 cores", out3["gpu4"].startswith("affinity_cpus=4 "),
              out3["gpu4"].splitlines()[0])
        check("gpu4 job got 4 distinct cores", len(set(res3["gpu4"]["cpus"])) == 4, str(res3["gpu4"]["cpus"]))
        check("gpu4 sees a device", "device=" in out3["gpu4"] and "device=-1" not in out3["gpu4"],
              out3["gpu4"].splitlines()[0])
        check("gpu4 utilisation sampled > 0", (res3["gpu4"].get("gpu_util_max") or 0) > 0,
              "max=%s mean=%s" % (res3["gpu4"].get("gpu_util_max"), res3["gpu4"].get("gpu_util_mean")))
        check("gpu4 and cpu1b overlap in time", overlap(res3["gpu4"], res3["cpu1b"]),
              "gpu4 %s..%s cpu1b %s..%s" % (res3["gpu4"]["start"], res3["gpu4"]["start"] + res3["gpu4"]["elapsed"],
                                            res3["cpu1b"]["start"], res3["cpu1b"]["start"] + res3["cpu1b"]["elapsed"]))
        check("gpu4 and cpu1b cores are disjoint",
              not (set(res3["gpu4"]["cpus"]) & set(res3["cpu1b"]["cpus"])),
              str((res3["gpu4"]["cpus"], res3["cpu1b"]["cpus"])))
        ok = all(x[1] for x in checks)
        for name, good, detail in checks:
            print(("PASS " if good else "FAIL ") + name + ("  [" + detail + "]" if detail else ""))
        print("RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        (POOL / "STOP").write_text("validation\n")
        try:
            pool_proc.terminate()
            pool_proc.wait(timeout=10)
        except Exception:
            pool_proc.kill()


if __name__ == "__main__":
    sys.exit(main())
