#!/usr/bin/env python3
"""Freeze the heterogeneous campaigns with the same protocol as finalize_lkh.py.

The shared implementation is parameterised through module globals, so this
wrapper only points it at the hetero camps, pool, service and output directory.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import finalize_lkh as F  # noqa: E402

F.CAMPS = ["hetero_G4", "hetero_S5", "hetero_S6"]
F.TEST = F.ROOT / "data" / "tsp" / "test10"
F.RES = F.ROOT / "results" / "hetero_final"
F.RUNS = F.RES / "runs"
F.SERVICE = "epicco-hetero.service"
F.STOP_SCRIPT = str(F.ROOT / "stop_hetero.sh")

if __name__ == "__main__":
    F.main()
