#!/usr/bin/env python3
"""Pinned single-core worker pool. Runs INSIDE a Slurm allocation (sbatch --wrap "python3 pool.py <root>").

Protocol (plain files under <root>):
  queue/<id>.json    {"cmd": [...], "cwd": str|None, "timeout": seconds, "stdout": path, "stderr": path|None, "env": {...}}
  running/<id>.json  the same file while the job runs
  done/<id>.json     {"id", "rc", "elapsed", "timed_out", "cpu", "start"}
Ids sort as priority then submission time, so the queue is FIFO within a priority.
By default, use the first hardware thread of each physical core in the worker's affinity.
SE_POOL_CPU_SLOTS=logical uses both sibling threads as separate slots.
A queue entry with "gpu": true needs one of this worker's CUDA slots and one CPU slot.
SE_POOL_CUDA_SLOTS defaults to one. A worker holds the host-local CUDA lock from
its first running GPU job until its last one exits, so separate workers cannot
combine their GPU slots. Set SE_POOL_CUDA_MPS=1 with a private MPS pipe directory.
"""
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def cpu_slots():
    mode = os.environ.get("SE_POOL_CPU_SLOTS", "physical")
    excl = {int(x) for x in os.environ.get("SE_POOL_EXCLUDE", "").replace(",", " ").split()}   # CPUs kept for the agent session
    cpus = sorted(os.sched_getaffinity(0) - excl)
    if mode == "logical":
        return cpus
    if mode != "physical":
        sys.exit("SE_POOL_CPU_SLOTS must be physical or logical")
    seen = {}
    for c in cpus:
        try:
            sib = open(f"/sys/devices/system/cpu/cpu{c}/topology/thread_siblings_list").read().strip()
        except OSError:
            sib = str(c)
        seen.setdefault(sib, c)
    return sorted(seen.values())


def try_cuda_lock():
    """Limit CUDA dispatch to one worker at a time across this user's pools."""
    fd = os.open(f"/tmp/epicco-cuda-{os.getuid()}.lock",
                 os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    except OSError:
        os.close(fd)
        raise
    return fd


def main(root):
    root = Path(root)
    gpu_device = os.environ.get("SE_POOL_CUDA_DEVICE", "")
    if "," in gpu_device or gpu_device == "-1":
        sys.exit("SE_POOL_CUDA_DEVICE must select a single CUDA device")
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
    slots = cpu_slots()
    gpu_slots = int(os.environ.get("SE_POOL_CUDA_SLOTS", "1"))
    gpu_mps = os.environ.get("SE_POOL_CUDA_MPS") == "1"
    mps_pipe = os.environ.get("CUDA_MPS_PIPE_DIRECTORY") if gpu_mps else None
    if gpu_device and not 1 <= gpu_slots <= len(slots):
        sys.exit("SE_POOL_CUDA_SLOTS must be between one and the number of Pool CPU cores")
    if gpu_mps and (not gpu_device or not mps_pipe or not (Path(mps_pipe) / "control").exists()):
        sys.exit("SE_POOL_CUDA_MPS=1 requires a selected GPU and a running private MPS daemon")
    gpu_policy = {"gpu": gpu_device or None, "gpu_slots": gpu_slots if gpu_device else 0, "gpu_mps": gpu_mps}
    gpu_lease = None
    free = list(slots)
    live = {}
    tags = {}
    info = {"pid": os.getpid(), "host": os.uname().nodename, "slots": slots, "job": os.environ.get("SLURM_JOB_ID"),
            "started": time.time(), **gpu_policy}
    (root / ("pool.info.w" + wid if wid else "pool.info")).write_text(json.dumps(info))
    last_hb = 0.0
    while True:
        now = time.time()
        for jid, (proc, job, t0, cpu, fo, fe, gpu_fd) in list(live.items()):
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
                tmp.write_text(json.dumps({"id": jid, "rc": rc, "elapsed": time.time() - t0, "timed_out": to,
                                           "cpu": cpu, "start": t0, "cpu_s": job.get("_cpu"),
                                           "gpu": gpu_device if gpu_fd is not None else None}))
                os.replace(tmp, d / (jid + ".json"))
                try:
                    (r / (jid + ".json")).unlink()
                except OSError:
                    pass
                free.append(cpu)
                del live[jid]
        gpu_live = sum(job[-1] is not None for job in live.values())
        if gpu_lease is not None and not gpu_live:
            os.close(gpu_lease)
            gpu_lease = None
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
            gpu_free = gpu_slots - gpu_live if gpu_device else 0
            while free and names:
                run = {}
                for _, lj, _, _, _, _, _ in live.values():
                    run[lj.get("tag") or ""] = run.get(lj.get("tag") or "", 0) + 1
                nm = min(names, key=lambda x: (x.split("_")[0], run.get(tags[x], 0), x))
                names.remove(nm)
                try:
                    job = json.loads((q / nm).read_text())
                except Exception:
                    continue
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
                gpu_fd = None
                if job.get("gpu"):
                    if not gpu_free:
                        continue
                    if gpu_lease is None:
                        gpu_lease = try_cuda_lock()
                        if gpu_lease is None:
                            gpu_free = 0
                            continue
                    gpu_fd = gpu_lease
                try:
                    os.replace(q / nm, r / nm)
                except OSError:
                    continue
                cpu = free.pop(0)
                env = dict(os.environ)
                env.update(job.get("env") or {})
                env["OMP_NUM_THREADS"] = "1"
                env.pop("CUDA_MPS_PIPE_DIRECTORY", None)
                if gpu_fd is not None and gpu_mps:
                    # The private server already selected the physical GPU and remapped its ordinals.
                    env.pop("CUDA_VISIBLE_DEVICES", None)
                    env["CUDA_MPS_PIPE_DIRECTORY"] = mps_pipe
                else:
                    env["CUDA_VISIBLE_DEVICES"] = gpu_device if gpu_fd is not None else ""
                fo = fe = None
                try:
                    fo = open(job["stdout"], "wb")
                    fe = open(job["stderr"], "wb") if job.get("stderr") else None
                    # The child holds the lease if the worker dies before reaping it.
                    proc = subprocess.Popen(job["cmd"], cwd=job.get("cwd"), stdout=fo,
                                            stderr=fe if fe is not None else subprocess.STDOUT,
                                            stdin=subprocess.DEVNULL, env=env, start_new_session=True,
                                            pass_fds=() if gpu_fd is None else (gpu_fd,),
                                            preexec_fn=(lambda c=cpu: os.sched_setaffinity(0, {c})))
                    live[jid] = (proc, job, time.time(), cpu, fo, fe or fo, gpu_fd)
                    if gpu_fd is not None:
                        gpu_free -= 1
                except Exception as ex:   # bad command: report instead of dying
                    for fh in (fo, fe):
                        if fh is not None:
                            fh.close()
                    tmp = d / (jid + ".tmp")
                    tmp.write_text(json.dumps({"id": jid, "rc": -1, "elapsed": 0.0, "timed_out": False, "cpu": cpu,
                                               "start": time.time(), "error": repr(ex),
                                               "gpu": gpu_device if gpu_fd is not None else None}))
                    os.replace(tmp, d / (jid + ".json"))
                    try:
                        (r / nm).unlink()
                    except OSError:
                        pass
                    free.append(cpu)
        if now - last_hb > 10:
            # atomic (11-16): write_text truncates first, and a reader that came in between saw an empty file = "pool not
            # reachable" for the judge, "worker dead" (its runs re-queued) for the main pool
            try:
                hbt = hbf.with_name(hbf.name + ".tmp")
                hbt.write_text(json.dumps({"t": now, "live": len(live), "free": len(free),
                                           "queued": len(os.listdir(q)), "gpu_live": sum(j[-1] is not None for j in live.values()),
                                           **gpu_policy}))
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
            hbf.unlink(missing_ok=True)
            break
        if term or (wid and (root / "STOP").exists()):
            for jid, (proc, job, t0, cpu, fo, fe, gpu_fd) in list(live.items()):     # give the unfinished runs back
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
