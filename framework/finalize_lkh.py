#!/usr/bin/env python3
"""Freeze the LKH campaigns and measure the best committed solver on the held-out test set.

Run after the wall-clock deadline (or with --force).  Steps:
  1. stop the campaigns, the pool and the systemd service;
  2. build every island's committed tree and score it on the frozen dev set;
  3. take the best island, build the original v0 tree and run both solvers on the
     independent test set with the same per-instance budget and three fresh seeds;
  4. write results/lkh_final/{summary.json,tables.md,costs.csv}, freeze the best
     tree and its diff against v0, and collect the run's resource statistics.

The test set is never read by the optimization: it is generated once from fresh
seeds and only touched here.
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FW = Path(__file__).resolve().parent
sys.path.insert(0, str(FW))
import problems.tsp as P  # noqa: E402

ROOT = Path(os.environ.get("SE_ROOT", FW.parent)).resolve()
CAMPS = [x for x in os.environ.get("SE_FINAL_CAMPS", "lkh_G3,lkh_S5,lkh_S6").split(",") if x]
DEV = ROOT / "data" / "tsp" / "dev10"
TEST = Path(os.environ.get("SE_FINAL_TEST", str(ROOT / "data" / "tsp" / "test10")))
RES = Path(os.environ.get("SE_FINAL_OUT", str(ROOT / "results" / "lkh_final")))
SERVICE = os.environ.get("SE_FINAL_SERVICE", "epicco-lkh.service")
STOP_SCRIPT = os.environ.get("SE_FINAL_STOP", str(ROOT / "stop_lkh.sh"))
RUNS = RES / "runs"
DEV_SEEDS = [1, 2]
TEST_SEEDS = [11, 12, 13]
K = 12
WORKERS = int(os.environ.get("FINALIZE_WORKERS", "6"))
RUN_LOCK = threading.Lock()


def log(msg):
    line = "%s %s" % (time.strftime("%F %T"), msg)
    print(line, flush=True)
    with open(RES / "finalize.log", "a") as f:
        f.write(line + "\n")


def read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return default


def camp_res(camp):
    c = read_json(ROOT / "camp" / camp / "camp.json", {}) or {}
    r = c.get("resources") or {}
    return max(1, int(r.get("cpus", 1))), (1 if int(r.get("gpu", 0)) else 0)


def committed_tree(camp):
    return ROOT / "camp" / camp / "enh" / "work" / "committed"


def v0_tree(camp):
    # A version directory is <v0>/{README.md,src/}; the judge's build tree is
    # <v0>/src (root holding README.md and the LKH sources under src/).
    return ROOT / "camp" / camp / "priv" / "versions" / "v0" / "src"


def build(tree, tag):
    dest = RES / "builds" / tag
    ok = dest / "bin" / "OK"
    solver = dest / "bin" / "solver"
    if ok.exists() and solver.exists():
        return solver
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(tree, dest / "src")
    (dest / "bin").mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    tb = env.get("SE_TOOLCHAIN_BIN", "")
    if tb:
        env["PATH"] = tb + ":" + env.get("PATH", "")
    log("build %s from %s" % (tag, tree))
    r = subprocess.run(["bash", "-c", P.BUILD, "build", str(dest / "bin")], cwd=str(dest / "src"),
                       env=env, capture_output=True, text=True, timeout=1200)
    if r.returncode != 0 or not solver.exists():
        raise SystemExit("BUILD FAILED for %s:\n%s" % (tag, (r.stdout + r.stderr)[-3000:]))
    ok.write_text(r.stdout + r.stderr)
    return solver


def run_one(solver, inst, seed, tag, serial=False):
    n = P.size(str(inst))
    T = P.time_limit(n)
    out = RUNS / tag / inst.stem
    out.mkdir(parents=True, exist_ok=True)
    sol = out / ("s%d.tour" % seed)
    prog = Path(str(sol) + ".PG.csv")
    if sol.exists():
        sol.unlink()
    if prog.exists():
        prog.unlink()
    cmd = [str(solver), str(inst), str(sol), "-t", "%.2f" % T, "-seed", str(seed),
           "-progress", str(prog), "-k", str(K)]
    if serial:
        RUN_LOCK.acquire()
    try:
        t0 = time.time()
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=T + 120)
            rc = r.returncode
        except subprocess.TimeoutExpired:
            rc = -1
        el = time.time() - t0
    finally:
        if serial:
            RUN_LOCK.release()
    v = P.verify(str(inst), str(sol))
    return {"instance": inst.stem, "size": n, "seed": seed, "cost": v["cost"], "ok": bool(v["ok"]),
            "msg": v["msg"], "elapsed": round(el, 3), "rc": rc, "progress": str(prog)}


def eval_tree(solver, inst_dir, seeds, tag, serial=False):
    insts = sorted(inst_dir.glob("*.tsp"))
    jobs = [(s, i) for i in insts for s in seeds]
    with ThreadPoolExecutor(max_workers=1 if serial else WORKERS) as ex:
        res = list(ex.map(lambda j: run_one(solver, j[1], j[0], tag, serial), jobs))
    return res


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def dev_score(rows, bks):
    """Equal weight per instance: mean percentage gap of this tree to the fixed LKH reference."""
    by = {}
    for r in rows:
        if r["ok"] and r["cost"]:
            by.setdefault(r["instance"], []).append(r["cost"])
    gaps = []
    for name, cs in by.items():
        ref = bks.get(name)
        if ref:
            gaps.append((mean(cs) / float(ref) - 1.0) * 100.0)
    return mean(gaps), gaps


def progress_points(path):
    pts = []
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                q = line.strip().split(";")
                if len(q) >= 2:
                    try:
                        pts.append((float(q[0]), float(q[1])))
                    except ValueError:
                        pass
    except OSError:
        pass
    return pts


def time_to_target(cand_prog, target):
    """Earliest time the candidate's reported cost is at most target, or None."""
    best = None
    for t, c in progress_points(cand_prog):
        if c <= target + 1e-9:
            best = t if best is None else min(best, t)
    return best


def compare(cand_rows, orig_rows):
    """Per-instance paired comparison of a candidate against the original solver."""
    def index(rows):
        return {(r["instance"], r["seed"]): r for r in rows}
    ic, io = index(cand_rows), index(orig_rows)
    per_inst, t2t, fails = {}, [], []
    for (name, seed), rc in sorted(ic.items()):
        ro = io.get((name, seed))
        if not rc["ok"] or not ro or not ro["ok"]:
            fails.append({"instance": name, "seed": seed, "cand": rc["msg"],
                          "orig": ro["msg"] if ro else "missing"})
            continue
        per_inst.setdefault(name, {"size": rc["size"], "cand": [], "orig": []})
        per_inst[name]["cand"].append(rc["cost"])
        per_inst[name]["orig"].append(ro["cost"])
        if ro["cost"]:
            t = time_to_target(rc["progress"], ro["cost"])
            t2t.append({"instance": name, "seed": seed, "T": P.time_limit(rc["size"]), "hit_time": t})
    table = []
    for name, d in sorted(per_inst.items(), key=lambda kv: (kv[1]["size"], kv[0])):
        mc, mo = mean(d["cand"]), mean(d["orig"])
        table.append({"instance": name, "size": d["size"], "cand": mc, "orig": mo,
                      "diff_pct": (mc / mo - 1.0) * 100.0 if mo else None})
    by_size = {}
    for r in table:
        by_size.setdefault(r["size"], []).append(r["diff_pct"])
    size_gap = {str(k): mean(v) for k, v in sorted(by_size.items())}
    wins = sum(1 for r in table if r["diff_pct"] is not None and r["diff_pct"] < -1e-9)
    losses = sum(1 for r in table if r["diff_pct"] is not None and r["diff_pct"] > 1e-9)
    hits = sum(1 for x in t2t if x["hit_time"] is not None)
    return {"per_instance": table, "per_size_gap_pct": size_gap,
            "overall_gap_pct_equal_size": mean(list(size_gap.values())),
            "wins_losses_ties": [wins, losses, len(table) - wins - losses],
            "time_to_target": {"seed_runs": len(t2t), "hits": hits,
                               "hit_rate": (hits / len(t2t)) if t2t else None,
                               "mean_lead_s": mean([x["T"] - x["hit_time"] for x in t2t
                                                    if x["hit_time"] is not None])},
            "failed_runs": fails}


def best_refused():
    """The refused candidate with the strongest measured dev improvement (most negative t)."""
    best = None
    for c in CAMPS:
        p = ROOT / "camp" / c / "priv" / "ledger.jsonl"
        if not p.exists():
            continue
        for line in p.read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") != "commit_refused" or not d.get("hash"):
                continue
            why = d.get("why", "")
            mt = re.search(r"t = ([+-]?\d+\.\d+)", why)
            mm = re.search(r"rounds measured: ([+-]?\d+\.\d+)%", why)
            t = float(mt.group(1)) if mt else 0.0
            mp = float(mm.group(1)) if mm else 0.0
            tree = ROOT / "camp" / c / "priv" / "builds" / d["hash"] / "src"
            if not tree.exists():
                continue
            key = (t, mp)
            if best is None or key < best["key"]:
                best = {"camp": c, "hash": d["hash"], "t": t, "mean_pct": mp,
                        "tree": str(tree), "key": key}
    return best


def stop_campaigns():
    log("stopping campaigns")
    for c in CAMPS:
        try:
            (ROOT / "camp" / c / "STOP").write_text("finalize\n")
        except OSError:
            pass
    subprocess.run(["systemctl", "--user", "stop", SERVICE],
                   capture_output=True, text=True)
    subprocess.run([STOP_SCRIPT], capture_output=True, text=True)
    pool = ROOT / "pool_lkh"
    try:
        (pool / "STOP").write_text("finalize\n")
    except OSError:
        pass
    for _ in range(120):
        q = list((pool / "queue").glob("*.json")) if (pool / "queue").exists() else []
        run = list((pool / "running").glob("*.json")) if (pool / "running").exists() else []
        if not q and not run:
            break
        time.sleep(2)
    time.sleep(2)


def resource_stats():
    stats = {}
    hcsv = ROOT / "logs" / "lkh_health.csv"
    rows = []
    if hcsv.exists():
        with open(hcsv) as f:
            rows = list(csv.DictReader(f))
    if rows:
        last = rows[-1]

        def col(k):
            vals = []
            for r in rows:
                try:
                    vals.append(float(r[k]))
                except (KeyError, TypeError, ValueError):
                    pass
            return vals

        stats = {
            "samples": len(rows),
            "start": rows[0].get("time"),
            "end": last.get("time"),
            "gpu_temp_max_c": max(col("gpu_temp_c")) if col("gpu_temp_c") else None,
            "gpu_temp_mean_c": mean(col("gpu_temp_c")),
            "cpu_temp_max_c": max(col("cpu_temp_c")) if col("cpu_temp_c") else None,
            "gpu_util_max": max(col("gpu_util")) if col("gpu_util") else None,
            "gpu_util_mean": mean(col("gpu_util")),
            "gpu_power_max_w": max(col("gpu_power_w")) if col("gpu_power_w") else None,
            "load1_max": max(col("load1")) if col("load1") else None,
            "load1_mean": mean(col("load1")),
            "requests": int(float(last.get("requests") or 0)),
            "input_tokens": int(float(last.get("input_tokens") or 0)),
            "output_tokens": int(float(last.get("output_tokens") or 0)),
            "cache_read_tokens": int(float(last.get("cache_read_tokens") or 0)),
            "cost_usd": float(last.get("cost_usd") or 0),
        }
        for tag in ("G3", "S5", "S6"):
            stats["%s_evals" % tag] = int(float(last.get("%s_evals" % tag) or 0))
    return stats


def ledger_stats(camp):
    out = {"versions": 0, "commits": 0, "evals": 0, "first_t": None, "last_t": None}
    p = ROOT / "camp" / camp / "priv" / "ledger.jsonl"
    if not p.exists():
        return out
    types = {}
    with open(p) as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            t = d.get("type", "?")
            types[t] = types.get(t, 0) + 1
            if out["first_t"] is None:
                out["first_t"] = d.get("t")
            out["last_t"] = d.get("t")
    out["events"] = types
    out["commits"] = types.get("commit", 0) + types.get("commit4", 0)
    out["evals"] = types.get("eval", 0) + types.get("eval4", 0) + types.get("probe", 0)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-stop", action="store_true")
    ap.add_argument("--skip-dev", action="store_true")
    a = ap.parse_args()

    RES.mkdir(parents=True, exist_ok=True)
    deadline = float((ROOT / "logs" / "lkh_deadline").read_text()) if (ROOT / "logs" / "lkh_deadline").exists() else 0
    if not a.force and time.time() < deadline:
        raise SystemExit("deadline %s has not passed; use --force" % time.strftime("%F %T", time.localtime(deadline)))
    if not a.no_stop:
        stop_campaigns()

    bks = read_json(DEV / "bks.json", {})
    # Build and score every island's committed tree on the frozen dev set.
    islands = []
    for c in CAMPS:
        tree = committed_tree(c)
        if not (tree / "src").exists():
            log("skip %s: no committed tree" % c)
            continue
        st = read_json(ROOT / "camp" / c / "priv" / "state.json", {})
        solver = build(tree, c)
        score, gaps = (0.0, []) if a.skip_dev else dev_score(eval_tree(solver, DEV, DEV_SEEDS, "dev_" + c), bks)
        islands.append({"camp": c, "version": st.get("version"), "hash": st.get("hash"),
                        "dev_gap_mean_pct": score, "dev_gaps": gaps, "solver": str(solver), "tree": str(tree)})
        log("%s v%s dev mean gap %.4f%%" % (c, st.get("version"), score))
    if not islands:
        raise SystemExit("no committed trees found")
    best = min(islands, key=lambda x: (x["dev_gap_mean_pct"], -(x["version"] or 0)))
    log("best island: %s v%s" % (best["camp"], best["version"]))

    orig_solver = build(v0_tree(best["camp"]), "v0")
    best_solver = Path(best["solver"])

    log("test set: best vs original, seeds %s" % TEST_SEEDS)
    best_gpu = camp_res(best["camp"])[1]
    rows_best = eval_tree(best_solver, TEST, TEST_SEEDS, "test_best", serial=bool(best_gpu))
    rows_orig = eval_tree(orig_solver, TEST, TEST_SEEDS, "test_v0")

    def index(rows):
        d = {}
        for r in rows:
            d[(r["instance"], r["seed"])] = r
        return d
    ib, io = index(rows_best), index(rows_orig)
    per_inst = {}
    t2t = []
    fails = []
    for (name, seed), rb in sorted(ib.items()):
        ro = io.get((name, seed))
        if not rb["ok"] or not ro or not ro["ok"]:
            fails.append({"instance": name, "seed": seed, "best": rb["msg"], "orig": ro["msg"] if ro else "missing"})
            continue
        per_inst.setdefault(name, {"size": rb["size"], "best": [], "orig": []})
        per_inst[name]["best"].append(rb["cost"])
        per_inst[name]["orig"].append(ro["cost"])
        if ro["cost"]:
            t = time_to_target(rb["progress"], ro["cost"])
            t2t.append({"instance": name, "seed": seed, "T": P.time_limit(rb["size"]), "hit_time": t,
                        "orig_cost": ro["cost"], "best_cost": rb["cost"]})

    table = []
    for name, d in sorted(per_inst.items(), key=lambda kv: (kv[1]["size"], kv[0])):
        mb, mo = mean(d["best"]), mean(d["orig"])
        table.append({"instance": name, "size": d["size"], "best": mb, "orig": mo,
                      "diff_pct": (mb / mo - 1.0) * 100.0 if mo else None})
    by_size = {}
    for r in table:
        by_size.setdefault(r["size"], []).append(r["diff_pct"])
    size_gap = {str(k): mean(v) for k, v in sorted(by_size.items())}
    overall = mean(list(size_gap.values()))
    wins = sum(1 for r in table if r["diff_pct"] is not None and r["diff_pct"] < -1e-9)
    losses = sum(1 for r in table if r["diff_pct"] is not None and r["diff_pct"] > 1e-9)
    ties = len(table) - wins - losses
    hits = sum(1 for x in t2t if x["hit_time"] is not None)
    ref = best_refused()
    ref_summary = None
    if ref:
        try:
            ref_solver = build(Path(ref["tree"]), "refused_%s_%s" % (ref["camp"], ref["hash"]))
            ref_rows = eval_tree(ref_solver, TEST, TEST_SEEDS, "test_refused",
                                 serial=bool(camp_res(ref["camp"])[1]))
            ref_summary = compare(ref_rows, rows_orig)
            ref_summary.update({"camp": ref["camp"], "hash": ref["hash"],
                                "dev_t": ref["t"], "dev_mean_diff_pct": ref["mean_pct"]})
            log("refused candidate %s/%s: test equal-size gap %.4f%%" % (
                ref["camp"], ref["hash"], ref_summary["overall_gap_pct_equal_size"]))
        except SystemExit as ex:
            log("refused candidate build failed: %s" % ex)
    summary = {
        "finished": time.strftime("%F %T"),
        "deadline": time.strftime("%F %T", time.localtime(deadline)) if deadline else None,
        "seeds": TEST_SEEDS,
        "budget_rule": "max(1, min(30, n/200)) s per run",
        "islands": [{k: v for k, v in i.items() if k != "solver"} for i in islands],
        "best": {"camp": best["camp"], "version": best["version"], "hash": best["hash"],
                 "dev_gap_mean_pct": best["dev_gap_mean_pct"]},
        "per_instance": table,
        "per_size_gap_pct": size_gap,
        "overall_gap_pct_equal_size": overall,
        "wins_losses_ties": [wins, losses, ties],
        "time_to_target": {"seed_runs": len(t2t), "hits": hits,
                           "hit_rate": (hits / len(t2t)) if t2t else None,
                           "mean_lead_s": mean([x["T"] - x["hit_time"] for x in t2t if x["hit_time"] is not None])},
        "failed_runs": fails,
        "best_refused": ref_summary,
        "resources": resource_stats(),
        "ledgers": {c: ledger_stats(c) for c in CAMPS},
    }
    (RES / "summary.json").write_text(json.dumps(summary, indent=1))

    with open(RES / "costs.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["instance", "size", "best_mean", "orig_mean", "diff_pct"])
        for r in table:
            w.writerow([r["instance"], r["size"], r["best"], r["orig"], "%.6f" % r["diff_pct"]])

    # Freeze the best tree (sources only) and the diff against v0.
    frozen = RES / "best_tree"
    if frozen.exists():
        shutil.rmtree(frozen)
    shutil.copytree(best["tree"], frozen, ignore=shutil.ignore_patterns("*.o", "*.a", "*.so", "solver"))
    patch = RES / "best.patch"
    with open(patch, "w") as f:
        subprocess.run(["diff", "-ruN", "--exclude=*.o", "--exclude=solver",
                        str(v0_tree(best["camp"])), str(frozen)], stdout=f, text=True)
    (RES / "best_version.json").write_text(json.dumps(
        {"camp": best["camp"], "version": best["version"], "hash": best["hash"],
         "dev_gap_mean_pct": best["dev_gap_mean_pct"], "patch_bytes": patch.stat().st_size}, indent=1))
    if ref:
        rp = RES / "best_refused.patch"
        with open(rp, "w") as f:
            subprocess.run(["diff", "-ruN", "--exclude=*.o", "--exclude=solver",
                            str(v0_tree(ref["camp"])), ref["tree"]], stdout=f, text=True)

    L = []
    L.append("# LKH-3 TSP 收尾结果（自动生成）\n")
    L.append("生成时间 %s；测试种子 %s；每实例预算 max(1,min(30,n/200)) 秒。\n" % (
        summary["finished"], TEST_SEEDS))
    L.append("最优 island：%s，版本 v%s，dev 集平均差距 %.4f%%。\n" % (
        best["camp"], best["version"], best["dev_gap_mean_pct"]))
    L.append("## 各 island 的 dev 表现\n")
    L.append("| island | 版本 | dev 平均差距(%) |")
    L.append("|---|---|---|")
    for i in islands:
        L.append("| %s | v%s | %.4f |" % (i["camp"], i["version"], i["dev_gap_mean_pct"]))
    L.append("\n## 独立测试集：最优解 vs 原始 LKH\n")
    L.append("| 实例 | n | 最优均值 | LKH 均值 | 差值(%) |")
    L.append("|---|---|---|---|---|")
    for r in table:
        L.append("| %s | %d | %.0f | %.0f | %+.4f |" % (r["instance"], r["size"], r["best"], r["orig"], r["diff_pct"]))
    L.append("\n按规模等权平均差距：%s" % ", ".join("n=%s: %+.4f%%" % (k, v) for k, v in size_gap.items()))
    L.append("\n五规模等权总平均差距：**%+.4f%%**（负值表示优于 LKH）\n" % overall)
    L.append("胜/负/平：%d / %d / %d；达到 LKH 最终解的时刻：%d/%d（提前平均 %.1f 秒）\n" % (
        wins, losses, ties, hits, len(t2t), summary["time_to_target"]["mean_lead_s"] or 0))
    if ref_summary:
        L.append("\n## 最佳未提交候选（未通过 dev 门禁，仅作创新效果参考）\n")
        L.append("来源 %s，hash %s；dev 上 t = %.2f，dev 平均差 %.4f%%。\n" % (
            ref_summary["camp"], ref_summary["hash"], ref_summary["dev_t"], ref_summary["dev_mean_diff_pct"]))
        L.append("| 实例 | n | 候选均值 | LKH 均值 | 差值(%) |")
        L.append("|---|---|---|---|---|")
        for r in ref_summary["per_instance"]:
            L.append("| %s | %d | %.0f | %.0f | %+.4f |" % (
                r["instance"], r["size"], r["cand"], r["orig"], r["diff_pct"]))
        w2, l2, t2 = ref_summary["wins_losses_ties"]
        L.append("\n五规模等权总平均差距：**%+.4f%%**（负值表示优于 LKH）；胜/负/平 %d / %d / %d。\n" % (
            ref_summary["overall_gap_pct_equal_size"], w2, l2, t2))
    R = summary["resources"]
    if R:
        L.append("## 资源消耗\n")
        L.append("- GPU 温度最高 %.0f°C，平均 %.1f°C；利用率平均 %.1f%%；功耗最高 %.1fW" % (
            R.get("gpu_temp_max_c") or 0, R.get("gpu_temp_mean_c") or 0,
            R.get("gpu_util_mean") or 0, R.get("gpu_power_max_w") or 0))
        L.append("- CPU 温度最高 %.0f°C，load1 平均 %.1f" % (R.get("cpu_temp_max_c") or 0, R.get("load1_mean") or 0))
        L.append("- 模型请求 %d 次，输入 %d tokens，输出 %d tokens，缓存读 %d tokens" % (
            R.get("requests", 0), R.get("input_tokens", 0), R.get("output_tokens", 0), R.get("cache_read_tokens", 0)))
        L.append("- 有效评测数：G3 %d，S5 %d，S6 %d" % (
            R.get("G3_evals", 0), R.get("S5_evals", 0), R.get("S6_evals", 0)))
    (RES / "tables.md").write_text("\n".join(L) + "\n")
    log("wrote %s" % (RES / "tables.md"))
    print("\n".join(L))


if __name__ == "__main__":
    main()
