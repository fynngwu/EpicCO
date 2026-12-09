#!/usr/bin/env python3
"""Create the three heterogeneous TSP island tasks.

Islands share the frozen dev10 set and the evaluation protocol but may start from
different seeds and use different compute budgets:

  hetero_G4  CPU-4 + GPU-1  starts from verified LKH-3 + gpu_ref CUDA ILS  (main)
  hetero_S5  CPU-1 + GPU-1  starts from the fixed CUDA ILS                  (scout)
  hetero_S6  CPU-4          starts from original LKH-3                      (scout)

The resources key is read by the judge and enforced by the pool (affinity for N
physical cores, one exclusive GPU, measured utilisation).
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEV = "/opt/epicco/data/tsp/dev10"
GPU = "/opt/epicco/upstream/tsp_gpu"
LKH = "/opt/epicco/upstream/lkh3"
G4 = "/opt/epicco/upstream/hetero_G4"

PROBLEM = {
    "problem_text": "The symmetric Euclidean Travelling Salesman Problem (TSP): visit every city exactly once and return to the start, minimising the sum of distances. An instance is a TSPLIB `TYPE : TSP` file with `EDGE_WEIGHT_TYPE : EUC_2D` and integer coordinates in NODE_COORD_SECTION; the distance between two cities is the Euclidean distance rounded to the nearest integer. A solution is a TSPLIB tour: a `TOUR_SECTION` with the city numbers 1..n, each exactly once, terminated by -1.",
    "time_text": "the `-t` argument is the whole end-to-end wall-clock budget of one run: T(n) = 0.4 * n seconds for n cities (40 s at n=100, 80 s at n=200, 200 s at n=500, 320 s at n=800, 400 s at n=1000). There is no cap and no per-size level; instance reading, initialisation, candidate construction, CPU-GPU transfer, search and output are all inside that budget",
    "io_text": "`solver <instance file> <solution file> -t <seconds> -seed <int> -progress <solution>.PG.csv`; it must write the TSPLIB tour and append `time;cost;best` lines to the progress file",
    "eval_minutes": "4",
    "class_text": "symmetric Euclidean TSP with integer coordinates, TSPLIB EUC_2D distances, no other constraint, with 100 to 1000 cities",
    "size_text": "`--n` is the number of cities (the service asks for sizes across the public benchmark's range, 100 to 1000).",
}

GPU_PROMPT = dict(PROBLEM)
GPU_PROMPT.update({
    "solver_text": "the correctness-verified CUDA 2-opt/Or-opt iterated local search in `src/` (fixed distances, checked tour/position updates, device-side deadline); start from this fixed seed and explore GPU-native search rather than preserving its architecture",
    "build_text": "nvcc -O3 -std=c++17 -arch=sm_89 -o solver src/*.cu src/*.cpp -lm, or a `src/build.sh` (receives the output directory as $1) / `src/Makefile.epicco` that you provide",
})
G4_PROMPT = dict(PROBLEM)
G4_PROMPT.update({
    "solver_text": "a correctness-verified strong LKH-3 CPU solver (the `src/` tree, built by `src/Makefile.epicco`); the fixed CUDA ILS reference is included under `gpu_ref/` for CPU-GPU heterogeneous designs. You may keep, rewrite or replace either side; the LKH architecture is a starting point, not a constraint",
    "build_text": "make -s -C src -f Makefile.epicco OUT=<bin>/solver (default LKH build), or a `src/build.sh` (receives the output directory as $1) that builds your combined CPU-GPU solver",
})
LKH_PROMPT = dict(PROBLEM)
LKH_PROMPT.update({
    "solver_text": "the original LKH-3 (Helsgaun's Lin-Kernighan-Helsgaun) with a thin single-process adapter (`src/epicco_cli.c`, `src/Makefile.epicco`). It is the reference CPU solver and a strong baseline; you may keep it, rebuild parts of it, or replace the engine",
    "build_text": "make -s -C src -f Makefile.epicco OUT=<bin>/solver, or a `src/build.sh` (receives the output directory as $1) that you provide",
})

V4 = {
    "base_seeds": [1, 2, 3, 4], "cand_seeds": [101, 102], "cand_step": 2, "max_seeds": 4,
    "probe_seeds": [101, 102], "t_accept": 1.7, "t_try": 0.5, "t_stop": 0.0,
    "rule": "decrease2", "rounds": 2, "t_second": 0.6, "paired": True,
    "fresh_after_fail": True, "screen_frac": 1, "min_inst": 8,
    "bands": True, "size_bands": True, "min_size_pairs": 4, "t_band": 2.0, "t_harm": 1.5,
    "speed_gate": True, "t_speed": 1.7, "speed_min_lead": 0.02, "speed_min_hit": 0.8,
    "q_speed_tol": 0.02, "q_speed_t": 1.0, "lazy_baseline": 1,
}

COMMON = {
    "problem": "tsp",
    "train_dir": DEV,
    "bks": DEV + "/bks.json",
    "dynamic_ref": False,
    "train_opts": {"k": 12},
    "seeds": [1],
    "batch_size": 4,
    "active_batches": 1,
    "budget_h": 12,
    "model": "deepseek-v4.1-flash",
    "prompt_template": "enhance_hetero_tsp.md",
    "v4": V4,
    "session_cap_s": 7200,
    "group": "hetero_tsp",
}

ISLANDS = [
    ("hetero_G4", "G4", G4, ["src", "gpu_ref"], ["README.md", "LICENSE", "Makefile"], 4, 1, "main",
     "This project is the main island of a CPU-GPU heterogeneous TSP research group. It starts from a correctness-verified strong LKH-3 CPU solver with the fixed CUDA ILS under gpu_ref/, and owns 4 physical CPU cores plus the exclusive GPU."),
    ("hetero_S5", "S5", GPU, ["src"], ["README.md", "LICENSE", "Makefile"], 1, 1, "scout",
     "This project is a GPU scout island. It starts from the CUDA ILS seed and owns 1 physical CPU core plus the exclusive GPU; the small CPU budget makes it test GPU-centric designs."),
    ("hetero_S6", "S6", LKH, ["src"], ["README.md"], 4, 0, "scout",
     "This project is the CPU scout island. It starts from original LKH-3 and owns 4 physical CPU cores, no GPU; it explores multi-core CPU search and provides CPU-side ideas to the GPU islands."),
]

for name, tag, up, subs, files, cpus, gpu, role, text in ISLANDS:
    task = dict(COMMON)
    opts = {"k": 12}
    if up in (GPU, G4):
        opts["starts"] = 64
    task.update({
        "upstream": up,
        "src_subdirs": subs,
        "src_files": files,
        "resources": {"cpus": cpus, "gpu": gpu},
        "train_opts": opts,
        "prompt": G4_PROMPT if up == G4 else (GPU_PROMPT if up == GPU else LKH_PROMPT),
        "role": role,
        "island_text": text,
        "peers": [x[0] for x in ISLANDS if x[0] != name],
    })
    p = HERE / ("hetero_tsp_%s.json" % tag)
    p.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")
    print("wrote", p.name, "cpus=%d gpu=%d" % (cpus, gpu))
