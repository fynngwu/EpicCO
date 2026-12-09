#!/usr/bin/env python3
"""Evaluate the final (uncommitted) work trees on the held-out test set.

The 12h campaign committed nothing, so the official finalizer can only compare
v0 with itself.  This script builds the three islands' final work trees and v0,
runs them on the independent test set with the same budget and seeds, and writes
a paired comparison under results/lkh_final/extra/.  It never touches the
official summary.
"""
import json
import os
import sys
from pathlib import Path

FW = Path(__file__).resolve().parent
sys.path.insert(0, str(FW))
import finalize_lkh as fl  # noqa: E402

EXTRA = fl.ROOT / "results" / "lkh_final" / "extra"
EXTRA.mkdir(parents=True, exist_ok=True)
fl.RES = EXTRA
fl.RUNS = EXTRA / "runs"

TREES = {
    "v0": fl.v0_tree("lkh_G3"),
    "g3_final": fl.ROOT / "camp" / "lkh_G3" / "enh" / "work" / "src",
    "s5_final": fl.ROOT / "camp" / "lkh_S5" / "enh" / "work" / "src",
    "s6_final": fl.ROOT / "camp" / "lkh_S6" / "enh" / "work" / "src",
}


def main():
    solvers = {}
    for tag, tree in TREES.items():
        if not (tree / "src").is_dir():
            raise SystemExit("missing tree %s: %s" % (tag, tree))
        solvers[tag] = str(fl.build(tree, tag))
    rows = {}
    for tag, solver in solvers.items():
        fl.log("test eval %s" % tag)
        rows[tag] = fl.eval_tree(solver, fl.TEST, fl.TEST_SEEDS, "test_" + tag)
    out = {}
    for tag in ("g3_final", "s5_final", "s6_final"):
        out[tag] = fl.compare(rows[tag], rows["v0"])
        fl.log("%s: equal-size gap %.4f%% (%dW/%dL/%dT), hit %s/%s" % (
            tag, out[tag]["overall_gap_pct_equal_size"],
            out[tag]["wins_losses_ties"][0], out[tag]["wins_losses_ties"][1],
            out[tag]["wins_losses_ties"][2],
            out[tag]["time_to_target"]["hits"], out[tag]["time_to_target"]["seed_runs"]))
    (EXTRA / "candidates_test.json").write_text(json.dumps(out, indent=1))

    L = ["# 三个 island 最终工作树在独立 test10 上的对照（非官方 commit 结果）", "",
         "测试种子 [%s]；预算 max(1,min(30,n/200)) 秒；对照为原始 v0。" %
         ", ".join(str(s) for s in fl.TEST_SEEDS), "",
         "| 树 | 等权平均差距(%) | 胜/负/平 | 达到 v0 解的时刻 |", "|---|---:|---|---|"]
    for tag, d in out.items():
        t2t = d["time_to_target"]
        L.append("| %s | %+.4f | %d/%d/%d | %d/%d |" % (
            tag, d["overall_gap_pct_equal_size"], *d["wins_losses_ties"],
            t2t["hits"], t2t["seed_runs"]))
    L += ["", "负值表示优于 v0。三个最终树都未通过 dev 门禁，因此都不是 committed 版本。", ""]
    for tag, d in out.items():
        L += ["## %s" % tag, "", "| 实例 | n | 候选均值 | v0 均值 | 差值(%) |",
              "|---|---:|---:|---:|---:|"]
        for r in d["per_instance"]:
            L.append("| %s | %d | %.1f | %.1f | %+.4f |" % (
                r["instance"], r["size"], r["cand"], r["orig"], r["diff_pct"]))
        L += ["", "按规模等权差距：%s" % json.dumps(d["per_size_gap_pct"]), ""]
    (EXTRA / "candidates_test.md").write_text("\n".join(L) + "\n")
    print(json.dumps({k: {"gap": v["overall_gap_pct_equal_size"],
                          "wlt": v["wins_losses_ties"],
                          "hit": v["time_to_target"]["hits"]} for k, v in out.items()},
                     indent=1))


if __name__ == "__main__":
    main()
