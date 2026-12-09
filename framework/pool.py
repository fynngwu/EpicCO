#!/usr/bin/env python3
"""Pinned multi-core worker pool. Runs INSIDE a Slurm allocation (sbatch --wrap "python3 pool.py <root>").

Protocol (plain files under <root>):
  queue/<id>.json    {"cmd": [...], "cwd": str|None, "timeout": seconds, "stdout": path, "stderr": path|None,
                      "env": {...}, "cpus": N, "gpu": 0|1}
  running/<id>.json  the same file while the job runs
  done/<id>.json     {"id", "rc", "elapsed", "timed_out", "cpu", "cpus", "cpu_limit", "start", "cpu_s",
                      "gpu_util_max", "gpu_mem_max"}
Ids sort as priority then submission time, so the queue is FIFO within a priority.
A job asks for N physical cores (default 1) and optionally one whole GPU.  The N cores are the first hardware
thread of N distinct physical cores, never the SMT siblings of each other; the process is pinned to them with
sched_setaffinity and OMP/TSP thread counts are set to N.  A GPU job starts only when a device is free and gets
CUDA_VISIBLE_DEVICES; the pool samples the device while the job runs so that "used a GPU" is measured, not assumed.
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def phys_slots():
    seen = {}
    excl = {int(x) for x in os.environ.get("SE_POOL_EXCLUDE", "").replace(",", " ").split()}   # CPUs kept for the agent session
    for c in sorted(os.sched_getaffinity(0) - excl):
        try:
            sib = open(f"/sys/devices/system/cpu/cpu{c}/topology/thread_siblings_list").read().strip()
        except OSError:
            sib = str(c)
        seen.setdefault(sib, c)
    return sorted(seen.values())


def main(root):
    root = Path(root)
    # SE_POOL_WORKER=<id>: an additional worker on the same spool, running in another Slurm job (more cores for one
    # campaign). It keeps its running jobs in its own directory and its own heartbeat file, never touches the main
    # pool's files, and gives its unfinished jobs back to the queue when it is told to stop (SIGTERM, STOP file).
    wid = os.environ.get("SE_POOL_WORKER", "")
    q, r, d = root / "queue", root / ("running_w" + wid if wid else "running"), root / "done"
    for p in (q, r, d):
        p.mkdir(parents=True, exist_ok=True)
    for f in r.glob("*.json"):            # jobs orphaned by a previous instance of THIS pool/worker: run them again
        os.replace(f, q / f.name)
    hbf = root / ("pool.hb.w" + wid if wid else "pool.hb")
    term = []
    signal.signal(signal.SIGTERM, lambda *a: term.append(1))
    slots = phys_slots()
    free = list(slots)
    # GPUs are scheduled like cores: a job that carries "gpu": 1 is started only when a device is free,
    # and gets CUDA_VISIBLE_DEVICES for that device.  SE_GPU_SHARE>1 lets several runs share one device.
    gpu_ids = [g for g in os.environ.get("SE_GPU_IDS", "").replace(",", " ").split() if g]
    try:
        gpu_share = max(1, int(os.environ.get("SE_GPU_SHARE", "1")))
    except ValueError:
        gpu_share = 1
    gpu_slots = [g for g in gpu_ids for _ in range(gpu_share)]
    gpu_free = list(gpu_slots)
    live = {}
    tags = {}
    info = {"pid": os.getpid(), "host": os.uname().nodename, "slots": slots, "job": os.environ.get("SLURM_JOB_ID"),
            "gpus": gpu_slots, "started": time.time()}
    (root / ("pool.info.w" + wid if wid else "pool.info")).write_text(json.dumps(info))
    last_hb = 0.0
    while True:
        now = time.monotonic()
        for jid, (proc, job, t0, cores, fo, fe, gpu) in list(live.items()):
            # reap with wait4 so that the CPU time of the run (process + its waited-for children) is recorded:
            # a run that consumed more CPU seconds than wall-clock seconds used more than one core
            el = now - t0
            to = False
            rc, ru = None, None
            try:
                pid, status, ru = os.wait4(proc.pid, os.WNOHANG)
                if pid != 0:
                    rc = -(status & 0x7f) if (status & 0x7f) else (status >> 8)
            except ChildProcessError:
                rc = 0
            if rc is None and el > float(job.get("timeout", 3600)):
                try:
                    os.killpg(proc.pid, 9)
                except OSError:
                    pass
                try:
                    _, _, ru = os.wait4(proc.pid, 0)
                except ChildProcessError:
                    pass
                rc, to = -9, True
            if rc is not None:
                proc.returncode = rc
                job["_cpu"] = (ru.ru_utime + ru.ru_stime) if ru is not None else None
                for fh in (fo, fe):
                    try:
                        fh.close()
                    except Exception:
                        pass
                tmp = d / (jid + ".tmp")
                tmp.write_text(json.dumps({"id": jid, "rc": rc, "elapsed": now - t0, "timed_out": to,
                                           "cpu": cores[0], "cpus": cores, "cpu_limit": len(cores),
                                           "start": t0, "submitted": job.get("submitted"),
                                           "wait_s": max(0.0, t0 - job["submitted"]) if job.get("submitted") else None,
                                           "cpu_s": job.get("_cpu"),
                                           "gpu": gpu,
                                           "gpu_util_max": job.get("_gpu_util_max"),
                                           "gpu_util_mean": (job["_gpu_util_sum"] / job["_gpu_samples"]
                                                             if job.get("_gpu_samples") else None),
                                           "gpu_mem_max": job.get("_gpu_mem_max")}))
                os.replace(tmp, d / (jid + ".json"))
                try:
                    (r / (jid + ".json")).unlink()
                except OSError:
                    pass
                free.extend(cores)
                if gpu is not None:
                    gpu_free.append(gpu)
                del live[jid]
        if free:
            try:
                names = sorted(n for n in os.listdir(q) if n.endswith(".json"))
            except OSError:
                names = []
            # fair sharing between campaigns that run at the same time: within a priority level the next core goes to
            # the campaign (job "tag") that currently has the fewest running jobs; FIFO inside a campaign
            for nm in names:
                if nm not in tags:
                    try:
                        tags[nm] = json.loads((q / nm).read_text()).get("tag") or ""
                    except Exception:
                        pass
            for nm in list(tags):
                if nm not in names:
                    del tags[nm]
            names = [nm for nm in names if nm in tags]
            while free and names:
                run = {}
                for _, (_, lj, _, _, _, _, _) in live.items():
                    run[lj.get("tag") or ""] = run.get(lj.get("tag") or "", 0) + 1
                # Pick the next job that can actually start: a GPU job waits when every device is busy.
                ordered = sorted(names, key=lambda x: (x.split("_")[0], run.get(tags[x], 0), x))
                nm, job = None, None
                for cand_nm in ordered:
                    try:
                        cand_job = json.loads((q / cand_nm).read_text())
                    except Exception:
                        names.remove(cand_nm)
                        continue
                    if cand_job.get("gpu") and not gpu_slots:
                        jid = cand_nm[:-5]
                        tmp = d / (jid + ".tmp")
                        tmp.write_text(json.dumps({"id": jid, "rc": -2, "elapsed": 0.0, "timed_out": False,
                                                   "cpu": None, "start": time.monotonic(),
                                                   "error": "job requests a GPU but SE_GPU_IDS is empty"}))
                        os.replace(tmp, d / (jid + ".json"))
                        try:
                            (q / cand_nm).unlink()
                        except OSError:
                            pass
                        names.remove(cand_nm)
                        continue
                    need = max(1, int(cand_job.get("cpus", 1)))
                    if need > len(slots):
                        jid = cand_nm[:-5]
                        tmp = d / (jid + ".tmp")
                        tmp.write_text(json.dumps({"id": jid, "rc": -2, "elapsed": 0.0, "timed_out": False,
                                                   "cpu": None, "start": time.monotonic(),
                                                   "error": "job requests %d cores but the pool has %d" % (need, len(slots))}))
                        os.replace(tmp, d / (jid + ".json"))
                        try:
                            (q / cand_nm).unlink()
                        except OSError:
                            pass
                        names.remove(cand_nm)
                        continue
                    if cand_job.get("gpu") and not gpu_free:
                        continue
                    if need > len(free):
                        continue
                    nm, job = cand_nm, cand_job
                    break
                if nm is None:
                    break
                names.remove(nm)
                jid = nm[:-5]
                if jid in live:
                    # this pool is already running that job: its file came back to the queue (a main pool that missed
                    # this worker's heartbeat for two minutes). Starting it again here would overwrite the entry of the
                    # live process, which would then never be reaped and its core never freed (bin packing run, 11-14:
                    # a worker went on with 4 of its 5 cores). Keep the one process and restore its marker.
                    try:
                        os.replace(q / nm, r / nm)
                    except OSError:
                        pass
                    continue
                try:
                    os.replace(q / nm, r / nm)
                except OSError:
                    continue
                ncpu = max(1, int(job.get("cpus", 1)))
                cores = [free.pop(0) for _ in range(ncpu)]
                env = dict(os.environ)
                env.update(job.get("env") or {})
                env["OMP_NUM_THREADS"] = str(ncpu)
                env["MKL_NUM_THREADS"] = str(ncpu)
                env["OPENBLAS_NUM_THREADS"] = str(ncpu)
                env["TSP_THREADS"] = str(ncpu)
                env["TSP_CPUS"] = str(ncpu)
                gpu = None
                if job.get("gpu"):
                    gpu = gpu_free.pop(0)
                    env["CUDA_VISIBLE_DEVICES"] = str(gpu)
                    env["SE_GPU_ID"] = str(gpu)
                try:
                    fo = open(job["stdout"], "wb")
                    fe = open(job["stderr"], "wb") if job.get("stderr") else subprocess.STDOUT
                    proc = subprocess.Popen(job["cmd"], cwd=job.get("cwd"), stdout=fo,
                                            stderr=(fe if job.get("stderr") else subprocess.STDOUT),
                                            stdin=subprocess.DEVNULL, env=env, start_new_session=True,
                                            preexec_fn=(lambda cs=cores: os.sched_setaffinity(0, set(cs))))
                    if not job.get("stderr"):
                        fe = fo
                    live[jid] = (proc, job, time.monotonic(), cores, fo, fe, gpu)
                except Exception as ex:   # bad command: report instead of dying
                    tmp = d / (jid + ".tmp")
                    tmp.write_text(json.dumps({"id": jid, "rc": -1, "elapsed": 0.0, "timed_out": False,
                                               "cpu": cores[0], "cpus": cores, "start": time.monotonic(),
                                               "error": repr(ex)}))
                    os.replace(tmp, d / (jid + ".json"))
                    try:
                        (r / nm).unlink()
                    except OSError:
                        pass
                    free.extend(cores)
                    if gpu is not None:
                        gpu_free.append(gpu)
        # Sample the device of every live GPU job: the evaluation records measured utilisation, never a build marker.
        for jid, (proc, job, t0, cores, fo, fe, gpu) in list(live.items()):
            if gpu is not None and now - job.get("_gpu_t", 0.0) > 2.0:
                job["_gpu_t"] = now
                try:
                    qout = subprocess.run(
                        ["nvidia-smi", "--id=%s" % gpu, "--query-gpu=utilization.gpu,memory.used",
                         "--format=csv,noheader,nounits"],
                        capture_output=True, text=True, timeout=3).stdout.strip().splitlines()[0]
                    util, mem = [float(x) for x in qout.split(",")[:2]]
                    job["_gpu_util_max"] = max(job.get("_gpu_util_max", 0.0), util)
                    job["_gpu_util_sum"] = job.get("_gpu_util_sum", 0.0) + util
                    job["_gpu_samples"] = job.get("_gpu_samples", 0) + 1
                    job["_gpu_mem_max"] = max(job.get("_gpu_mem_max", 0.0), mem)
                except Exception:
                    pass
        if now - last_hb > 10:
            # atomic (11-16): write_text truncates first, and a reader that came in between saw an empty file = "pool not
            # reachable" for the judge, "worker dead" (its runs re-queued) for the main pool
            try:
                hbt = hbf.with_name(hbf.name + ".tmp")
                hbt.write_text(json.dumps({"t": now, "live": len(live), "free": len(free), "queued": len(os.listdir(q)),
                                           "gpu_free": len(gpu_free), "gpu_total": len(gpu_slots)}))
                os.replace(hbt, hbf)
            except OSError:
                pass
            last_hb = now
            if not wid:
                # a worker whose heartbeat stopped (its job died): its unfinished runs go back to the queue
                for wd in root.glob("running_w*"):
                    try:
                        age = now - json.loads((root / ("pool.hb.w" + wd.name[9:])).read_text())["t"]
                    except Exception:
                        age = 1e9
                    if age > 120:
                        for f in wd.glob("*.json"):
                            try:
                                os.replace(f, q / f.name)
                            except OSError:
                                pass
        if (root / "STOP").exists() and not live:
            break
        if term or (wid and (root / "STOP").exists()):
            for jid, (proc, job, t0, cores, fo, fe, gpu) in list(live.items()):     # give the unfinished runs back
                try:
                    os.killpg(proc.pid, 9)
                except OSError:
                    pass
                try:
                    os.replace(r / (jid + ".json"), q / (jid + ".json"))
                except OSError:
                    pass
            try:
                hbf.unlink()
            except OSError:
                pass
            break
        time.sleep(0.1)


if __name__ == "__main__":
    main(sys.argv[1])
