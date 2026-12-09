#!/usr/bin/env python3
"""Independent final comparison on the held-out test set.

Runs the best heterogeneous island and the strong baselines through the same
executor (same T(n)=0.4n budget, same verification, same timeout rules):

  lkh1  original LKH-3, 1 physical core
  lkh4  four independent LKH starts on 4 cores (best of four)
  eax   vendored GA-EAX-restart, wall-clock adapter, 1 core
  gpu   fixed CUDA ILS, 1 core + exclusive GPU, 64 starts
  best  the chosen island solver with its declared resources

  python3 framework/final_compare.py --test data/tsp/test10 --seeds 11 12 13 \
      --best /path/to/build/bin --best-cpus 4 --best-gpu 0
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

FW = Path(__file__).resolve().parent
ROOT = FW.parent
sys.path.insert(0, str(FW))
import executor  # noqa: E402
import problems.tsp as P  # noqa: E402


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def run_solver(name, bindir, insts, seeds, out, *, cpus=1, gpu=None, starts=None, workers=4, extra=None):
    cores = executor.physical_cores()[:max(1, cpus)]
    jobs = []
    for inst in insts:
        for s in seeds:
            opts = dict(extra or {"k": 12})
            if starts:
                opts["starts"] = starts
            jobs.append({"bindir": str(bindir), "inst_path": str(inst), "outdir": str(out / name / inst.stem),
                         "seed": s, "opts": opts, "cpus": cpus, "gpu": gpu, "cores": cores, "tag": name})
    rows = executor.run_many(P, jobs, 1 if (gpu is not None or cpus > 1) else workers, tag=name)
    return rows


def index(rows):
    d = {}
    for r in rows:
        d[(r["instance"], r["seed"])] = r
    return d


def time_to_target(prog, target):
    best = None
    for t, c in prog:
        if c <= target + 1e-9:
            best = t if best is None else min(best, t)
    return best


def confirm_at_key_times(name, bindir, rows, ref_rows, out, kw, k, opts):
    """Re-run the solver at the claimed hit times and verify it really reaches the target.

    A progress curve is written by the solver itself; only its last point is checked
    against an independently recomputed tour.  For up to k of the largest claimed
    leads, rerun with a budget of hit+2 s on the same seed and require the verified
    final cost to be at most the reference cost.  This makes the headline
    time-to-target claim rest on real tours, not on the reported curve.
    """
    if not k:
        return None
    ir = index(ref_rows)
    cand = []
    for r in rows:
        rr = ir.get((r["instance"], r["seed"]))
        if not r["ok"] or not rr or not rr["ok"] or not r.get("progress_streaming"):
            continue
        hit = time_to_target(r["progress"], rr["cost"])
        T = P.time_limit(r["size"])
        if hit is None or hit >= T - 1.0:
            continue
        cand.append((T - hit, r, rr, hit))
    cand.sort(key=lambda x: -x[0])
    checked = []
    cpus = kw.get("cpus", 1)
    cores = executor.physical_cores()[:max(1, cpus)]
    for lead, r, rr, hit in cand[:k]:
        rec = executor.run_local(P, bindir, r["inst_path"], out / "confirm" / name / Path(r["inst_path"]).stem,
                                 r["seed"], T=max(2.0, hit + 2.0), opts=opts,
                                 cpus=cpus, gpu=kw.get("gpu"), cores=cores)
        checked.append({"instance": r["instance"], "seed": r["seed"], "hit_s": hit,
                        "budget_s": rec["T"], "ref_cost": rr["cost"], "cost": rec["cost"],
                        "ok": rec["ok"], "reached": bool(rec["ok"] and rec["cost"] is not None
                                                         and rec["cost"] <= rr["cost"]),
                        "msg": rec["msg"]})
    return {"attempted": len(checked), "reached": sum(1 for c in checked if c["reached"]),
            "pairs": checked}


def compare(name, cand, ref):
    ic, ir = index(cand), index(ref)
    per, t2t, fails = {}, [], []
    for key, rc in sorted(ic.items()):
        rr = ir.get(key)
        if not rc["ok"] or not rr or not rr["ok"]:
            fails.append({"instance": key[0], "seed": key[1],
                          "cand": rc["msg"], "ref": rr["msg"] if rr else "missing"})
            continue
        per.setdefault(key[0], {"size": rc["size"], "cand": [], "ref": []})
        per[key[0]]["cand"].append(rc["cost"])
        per[key[0]]["ref"].append(rr["cost"])
        if rr["cost"]:
            t = time_to_target(rc["progress"], rr["cost"]) if rc["progress_streaming"] else None
            t2t.append({"T": P.time_limit(rc["size"]), "hit": t})
    table, by_size = [], {}
    for nm, d in sorted(per.items(), key=lambda kv: (kv[1]["size"], kv[0])):
        mc, mr = mean(d["cand"]), mean(d["ref"])
        row = {"instance": nm, "size": d["size"], "cand": mc, "ref": mr,
               "diff_pct": (mc / mr - 1.0) * 100.0 if mr else None}
        table.append(row)
        if row["diff_pct"] is not None:
            by_size.setdefault(d["size"], []).append(row["diff_pct"])
    gaps = {str(k): mean(v) for k, v in sorted(by_size.items())}
    wins = sum(1 for r in table if r["diff_pct"] is not None and r["diff_pct"] < -1e-9)
    losses = sum(1 for r in table if r["diff_pct"] is not None and r["diff_pct"] > 1e-9)
    hits = [x for x in t2t if x["hit"] is not None]
    return {"name": name, "per_instance": table, "per_size_gap_pct": gaps,
            "overall_gap_pct_equal_size": mean(list(gaps.values())),
            "wins_losses_ties": [wins, losses, len(table) - wins - losses],
            "time_to_target": {"pairs": len(t2t), "hits": len(hits),
                               "hit_rate": (len(hits) / len(t2t)) if t2t else None,
                               "mean_lead_s": mean([x["T"] - x["hit"] for x in hits])},
            "failed_runs": fails}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", default=str(ROOT / "data" / "tsp" / "test10"))
    ap.add_argument("--seeds", type=int, nargs="+", default=[11, 12, 13])
    ap.add_argument("--out", default=str(ROOT / "results" / "final_compare"))
    ap.add_argument("--best", required=True, help="directory holding the best island's solver")
    ap.add_argument("--best-cpus", type=int, default=1)
    ap.add_argument("--best-gpu", type=int, default=None)
    ap.add_argument("--tuned", default=None, help="directory holding the previous campaign's best candidate solver")
    ap.add_argument("--limit", type=int, default=0, help="only the first N instances (smoke test)")
    ap.add_argument("--confirm", type=int, default=0,
                    help="re-run up to N largest claimed speedups at their hit time and verify the tour")
    ap.add_argument("--ablate", action="store_true",
                    help="also run the best solver with the GPU off and with one CPU core")
    ap.add_argument("--skip", nargs="*", default=[])
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    insts = sorted(Path(a.test).glob("*.tsp"))
    if a.limit:
        insts = insts[:a.limit]

    specs = {
        "lkh1": (ROOT / "upstream" / "lkh3", dict(cpus=1)),
        "lkh4": (ROOT / "upstream" / "lkh3", dict(cpus=4, starts=None, workers=4, multi=True)),
        "eax": (ROOT / "upstream" / "eax" / "bin", dict(cpus=1, workers=2)),
        "gpu": (ROOT / "upstream" / "tsp_gpu", dict(cpus=1, gpu=0, starts=64)),
        "gpu_cpu": (ROOT / "upstream" / "tsp_gpu", dict(cpus=1, extra={"k": 12, "cpu": True})),
        "best": (Path(a.best), dict(cpus=a.best_cpus, gpu=a.best_gpu)),
    }
    specs["lkh_tuned"] = ((Path(a.tuned) if a.tuned else ROOT / "upstream" / "lkh3"),
                          dict(cpus=1, extra={"k": 12, "max_breadth": 3}))
    if a.ablate:
        # Same algorithm, weaker resources: separates the algorithmic gain from the extra hardware.
        if a.best_gpu is not None:
            specs["best_nogpu"] = (Path(a.best), dict(cpus=a.best_cpus, gpu=None))
        if a.best_cpus > 1:
            specs["best_1cpu"] = (Path(a.best), dict(cpus=1, gpu=a.best_gpu))
    rows, confirm = {}, {}
    for name, (bindir, kw) in specs.items():
        if name in a.skip:
            continue
        if not (bindir / "solver").exists():
            print("skip %s: no %s/solver" % (name, bindir))
            continue
        if kw.pop("multi", False):
            # four independent starts, one per core, best tour wins (per instance-seed)
            cores = executor.physical_cores()[:4]
            jobs = []
            for inst in insts:
                for sd in a.seeds:
                    for k in range(4):
                        jobs.append({"bindir": str(bindir), "inst_path": str(inst),
                                     "outdir": str(out / name / inst.stem), "seed": sd * 10 + k,
                                     "opts": {"k": 12}, "cpus": 1, "cores": [cores[k]], "tag": name})
            allr = executor.run_many(P, jobs, 4, tag=name)
            best = {}
            for r in allr:
                key = (r["instance"], r["seed"] // 10)
                if r["ok"] and (key not in best or r["cost"] < best[key]["cost"]):
                    best[key] = dict(r, seed=key[1])
            rows[name] = list(best.values())
        else:
            rows[name] = run_solver(name, bindir, insts, a.seeds, out, **kw)
            if a.confirm and name != "lkh1" and "lkh1" in rows:
                opts = dict({"k": 12}, **(kw.get("extra") or {}))
                if kw.get("starts"):
                    opts["starts"] = kw["starts"]
                confirm[name] = confirm_at_key_times(name, bindir, rows[name], rows["lkh1"], out, kw,
                                                     a.confirm, opts)
                print("%-5s key-time confirmation: %d/%d reached" % (
                    name, confirm[name]["reached"], confirm[name]["attempted"]), flush=True)
        ok = sum(1 for r in rows[name] if r["ok"])
        print("%-5s %d/%d valid" % (name, ok, len(rows[name])), flush=True)

    ref = rows.get("lkh1") or rows.get("best")
    summary = {"budget_rule": "T(n)=0.4*n", "seeds": a.seeds, "instances": [i.stem for i in insts],
               "confirm": confirm, "comparisons": {},
               "valid": {k: sum(1 for r in v if r["ok"]) for k, v in rows.items()}}
    for name, rs in rows.items():
        if name in ("lkh1", "best") or ref is None:
            continue
        summary["comparisons"][name] = compare(name, rs, ref)
    if "best" in rows and "lkh1" in rows:
        summary["comparisons"]["best_vs_lkh1"] = compare("best", rows["best"], rows["lkh1"])
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str))

    L = ["# Final comparison (T(n)=0.4n, seeds %s)" % a.seeds, ""]
    if "lkh1" in rows:
        base = compare("lkh1", rows["lkh1"], rows["lkh1"])
        L += ["Reference: original LKH-3 on one core.", ""]
    L += ["| solver | mean equal-size gap vs LKH-1 (%) | wins/losses/ties | valid |", "|---|---|---|---|"]
    for name in rows:
        if name == "lkh1":
            continue
        c = summary["comparisons"].get(name) or summary["comparisons"].get(name + "_vs_lkh1")
        if not c:
            continue
        w, l, t = c["wins_losses_ties"]
        L.append("| %s | %s | %d/%d/%d | %d/%d |" % (
            name, ("%+.4f" % c["overall_gap_pct_equal_size"]) if c["overall_gap_pct_equal_size"] is not None else "n/a",
            w, l, t, summary["valid"][name], len(rows[name])))
    (out / "tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
