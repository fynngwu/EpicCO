#!/usr/bin/env python3
"""Unit tests for the TSP evolution gate and progress validation (synthetic results).

Formal algorithm improvements still need real runs; these tests only pin the decision logic:
quality improvements, speed improvements, degradation, invalid runs, partial-size effects,
zero variance, and the progress checks that make time-to-target meaningful.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "framework"))
import judge  # noqa: E402
import problems.tsp as tsp  # noqa: E402


class J:
    band = judge.Judge.band
    v4_size_stats = judge.Judge.v4_size_stats
    v4_speed = judge.Judge.v4_speed
    _time_to_target = staticmethod(judge.Judge._time_to_target)
    speed_pass = judge.Judge.speed_pass
    size_pass = judge.Judge.size_pass
    band_pass = judge.Judge.band_pass
    v4_bandstats = judge.Judge.v4_bandstats
    gate4 = judge.Judge.gate4

    def __init__(self):
        self.train = []
        for i, n in enumerate((100, 100, 200, 200, 500, 500, 800, 800, 1000, 1000)):
            self.train.append(("i%d" % i, "/tmp/i%d.tsp" % i, n))
        self.C = {"v4": {
            "t_accept": 1.7, "t_try": 0.5, "t_band": 2.0, "t_harm": 1.5,
            "rule": "decrease2", "rounds": 2, "t_second": 0.6,
            "size_bands": True, "min_size_pairs": 4,
            "speed_gate": True, "t_speed": 1.7, "speed_min_lead": 0.02,
            "speed_min_hit": 0.8, "min_inst": 8, "min_speed_instances": 8,
            "q_speed_tol": 0.02, "q_speed_t": 1.0,
        }}


def ps(mean, se, t=None, n=10):
    if t is None:
        t = mean / se if se > 0 else (999.0 if mean > 0 else (0.0 if mean == 0 else -999.0))
    return {"mean": mean, "se": se, "t": t, "n": n, "seeds": [1, 2], "base_seeds": [1, 2],
            "wins": 0, "losses": 0, "bands": {}}


def sp(mean, se, n=20, inst=10, hit=1.0, sizes=None):
    t = mean / se if se > 0 else (999.0 if mean > 0 else (0.0 if mean == 0 else -999.0))
    return {"mean": mean, "se": se, "t": t, "n": n, "inst": inst, "hits": int(n * hit),
            "hit_rate": hit, "wins": 0, "losses": 0, "sizes": sizes or {}}


def mc(fails=0):
    return {"fails": fails, "train_gap": 0.0}


class GateTests(unittest.TestCase):
    def setUp(self):
        self.j = J()

    def test_quality_improvement_accepted(self):
        ok, why = self.j.gate4("h", "ch", mc(), ps(-0.2, 0.05), None)
        self.assertTrue(ok, why)

    def test_degradation_rejected(self):
        ok, why = self.j.gate4("h", "ch", mc(), ps(0.2, 0.05), None)
        self.assertFalse(ok, why)

    def test_invalid_run_rejected(self):
        ok, why = self.j.gate4("h", "ch", mc(fails=1), ps(-0.5, 0.05), None)
        self.assertFalse(ok, why)

    def test_speed_improvement_accepted_when_quality_flat(self):
        ok, why = self.j.gate4("h", "ch", mc(), ps(0.0, 0.01), None, sp=sp(0.05, 0.01))
        self.assertTrue(ok, why)
        self.assertIn("speed", why)

    def test_speed_rejected_when_quality_degrades(self):
        ok, why = self.j.gate4("h", "ch", mc(), ps(0.1, 0.02), None, sp=sp(0.10, 0.01))
        self.assertFalse(ok, why)

    def test_speed_rejected_when_lead_too_small(self):
        ok, why = self.j.gate4("h", "ch", mc(), ps(0.0, 0.01), None, sp=sp(0.01, 0.001))
        self.assertFalse(ok, why)

    def test_zero_variance_speed_accepted(self):
        ok, why = self.j.gate4("h", "ch", mc(), ps(0.0, 0.0), None, sp=sp(0.03, 0.0))
        self.assertTrue(ok, why)

    def test_partial_size_quality_accepted(self):
        sz = {100: {"n": 4, "mean": -0.2, "se": 0.02, "t": -10.0, "wins": 4, "losses": 0}}
        ok, why = self.j.gate4("h", "ch", mc(), ps(-0.01, 0.02), None, sz=sz)
        self.assertTrue(ok, why)
        self.assertIn("size", why)

    def test_partial_size_speed_accepted(self):
        sizes = {1000: {"n": 4, "mean": 0.06, "se": 0.01, "t": 6.0, "hits": 4}}
        ok, why = self.j.gate4("h", "ch", mc(), ps(0.0, 0.01), None, sp=sp(0.0, 0.01, sizes=sizes))
        self.assertTrue(ok, why)

    def test_size_win_with_another_size_loss_rejected(self):
        sz = {100: {"n": 4, "mean": -0.2, "se": 0.02, "t": -10.0, "wins": 4, "losses": 0},
              1000: {"n": 4, "mean": 0.2, "se": 0.02, "t": 10.0, "wins": 0, "losses": 4}}
        ok, why = self.j.gate4("h", "ch", mc(), ps(-0.01, 0.02), None, sz=sz)
        self.assertFalse(ok, why)

    def test_identical_tree_rejected(self):
        ok, why = self.j.gate4("h", "h", mc(), ps(-0.5, 0.01), None)
        self.assertFalse(ok, why)

    def test_speed_nonstreaming_is_not_comparable(self):
        cc, kc = {}, {}
        for i in range(10):
            n = self.j.train[i][2]
            for s in (1, 2):
                cc["train__i%d__s%d" % (i, s)] = {
                    "ok": True, "cost": 1000, "T": 40.0, "progress_ok": True,
                    "progress_streaming": True, "progress": [[0.0, 1100], [1.0, 1000]]}
                kc["train__i%d__s%d" % (i, s)] = {
                    "ok": True, "cost": 1000, "T": 40.0, "progress_ok": True,
                    "progress_streaming": False, "progress": [[39.0, 1000]]}
        self.assertIsNone(self.j.v4_speed([t[0] for t in self.j.train], cc, [1, 2], kc, [1, 2]))

    def test_speed_candidate_faster(self):
        cc, kc = {}, {}
        for i in range(10):
            for s in (1, 2):
                cc["train__i%d__s%d" % (i, s)] = {
                    "ok": True, "cost": 1000, "T": 40.0, "progress_ok": True,
                    "progress_streaming": True, "progress": [[0.0, 1100], [1.0, 1000], [40.0, 1000]]}
                kc["train__i%d__s%d" % (i, s)] = {
                    "ok": True, "cost": 1000, "T": 40.0, "progress_ok": True,
                    "progress_streaming": True, "progress": [[0.0, 1100], [20.0, 1000], [40.0, 1000]]}
        s = self.j.v4_speed([t[0] for t in self.j.train], cc, [1, 2], kc, [1, 2])
        self.assertAlmostEqual(s["mean"], (20.0 - 1.0) / 40.0, places=6)
        self.assertGreater(s["t"], 1.7)


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sol = os.path.join(self.tmp, "x.sol")

    def write(self, text):
        Path(self.sol).write_text("TOUR_SECTION\n1\n2\n3\n-1\n")
        Path(self.sol + ".PG.csv").write_text(text)

    def test_valid_progress(self):
        self.write("0.1;100;100\n1.0;90;90\n")
        j = object.__new__(judge.Judge)
        r = j.progress_check(self.sol, {"ok": True, "cost": 90})
        self.assertTrue(r["ok"])
        self.assertTrue(r["streaming"])

    def test_final_cost_mismatch_rejected(self):
        self.write("0.1;100;100\n1.0;80;80\n")
        j = object.__new__(judge.Judge)
        r = j.progress_check(self.sol, {"ok": True, "cost": 90})
        self.assertFalse(r["ok"])
        self.assertIn("verified", r["msg"])

    def test_nonmonotone_rejected(self):
        self.write("0.1;100;100\n0.05;90;90\n")
        j = object.__new__(judge.Judge)
        r = j.progress_check(self.sol, {"ok": True, "cost": 90})
        self.assertFalse(r["ok"])

    def test_increasing_cost_rejected(self):
        self.write("0.1;100;100\n0.2;110;110\n")
        j = object.__new__(judge.Judge)
        r = j.progress_check(self.sol, {"ok": True, "cost": 110})
        self.assertFalse(r["ok"])


class BudgetTests(unittest.TestCase):
    def test_unified_budget(self):
        for n, t in ((100, 40.0), (200, 80.0), (500, 200.0), (800, 320.0), (1000, 400.0)):
            self.assertAlmostEqual(tsp.time_limit(n), t)
        self.assertEqual(tsp.io_slack("x"), 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
