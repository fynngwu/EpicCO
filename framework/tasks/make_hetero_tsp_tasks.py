#!/usr/bin/env python3
"""Create the three heterogeneous TSP island tasks.

Islands share the frozen dev10 set and the evaluation protocol but may start from
different seeds and use different compute budgets:

  hetero_G4  GPU-4  starts from the CUDA ILS solver   (main)
  hetero_S5  GPU-1  starts from the CUDA ILS solver   (scout)
  hetero_S6  CPU-4  starts from original LKH-3        (scout)

The resources key is read by the judge and enforced by the pool (affinity for N
physical cores, one exclusive GPU, measured utilisation).
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEV = "/opt/epicco/data/tsp/dev10"
GPU = "/opt/epicco/upstream/tsp_gpu"
LKH = "/opt/epicco/upstream/lkh3"

PROBLEM = {
    "problem_text": "The symmetric Euclidean Travelling Salesman Problem (TSP): visit every city exactly once and return to the start, minimising the sum of distances. An instance is a TSPLIB `TYPE : TSP` file with `EDGE_WEIGHT_TYPE : EUC_2D` and integer coordinates in NODE_COORD_SECTION; the distance between two cities is the Euclidean distance rounded to the nearest integer. A solution is a TSPLIB tour: a `TOUR_SECTION` with the city numbers 1..n, each exactly once, terminated by -1.",
    "time_text": "the `-t` argument is the whole wall-clock budget of one run: max(1, min(30, n/200)) seconds for n cities (1 s at n=100 and n=200, 2.5 s at n=500, 4 s at n=800, 5 s at n=1000). Instance reading, initialisation, candidate construction, CPU-GPU transfer, search and output are all inside that budget",
    "io_text": "`solver <instance file> <solution file> -t <seconds> -seed <int> -progress <solution>.PG.csv`; it must write the TSPLIB tour and append `time;cost;best` lines to the progress file",
    "eval_minutes": "4",
    "class_text": "symmetric Euclidean TSP with integer coordinates, TSPLIB EUC_2D distances, no other constraint, with 100 to 1000 cities",
    "size_text": "`--n` is the number of cities (the service asks for sizes across the public benchmark's range, 100 to 1000).",
}

GPU_PROMPT = dict(PROBLEM)
GPU_PROMPT.update({
    "solver_text": "the existing CUDA 2-opt/Or-opt iterated local search in `src/` (a reference seed; it is known to produce invalid tours at high start counts under some seeds, so establishing correctness is a legitimate first step)",
    "build_text": "nvcc -O3 -std=c++17 -arch=sm_89 -o solver src/*.cu src/*.cpp -lm, or a `src/build.sh` (receives the output directory as $1) / `src/Makefile.epicco` that you provide",
})
LKH_PROMPT = dict(PROBLEM)
LKH_PROMPT.update({
    "solver_text": "the original LKH-3 (Helsgaun's Lin-Kernighan-Helsgaun) with a thin single-process adapter (`src/epicco_cli.c`, `src/Makefile.epicco`). It is the reference CPU solver and a strong baseline; you may keep it, rebuild parts of it, or replace the engine",
    "build_text": "make -s -C src -f Makefile.epicco OUT=<bin>/solver, or a `src/build.sh` (receives the output directory as $1) that you provide",
})

V4 = {"base_seeds": [1, 2], "cand_seeds": [101, 102], "cand_step": 2, "max_seeds": 2,
      "probe_seeds": [101, 102], "t_accept": 1.7, "t_try": 0.5, "t_stop": 0.0,
      "screen": "auto"}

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
    ("hetero_G4", "G4", GPU, ["src"], ["README.md", "LICENSE", "Makefile"], 4, 1, "main",
     "This project is the main island of a CPU-GPU heterogeneous TSP research group. It starts from the CUDA ILS seed and owns 4 physical CPU cores plus the exclusive GPU."),
    ("hetero_S5", "S5", GPU, ["src"], ["README.md", "LICENSE", "Makefile"], 1, 1, "scout",
     "This project is a GPU scout island. It starts from the CUDA ILS seed and owns 1 physical CPU core plus the exclusive GPU; the small CPU budget makes it test GPU-centric designs."),
    ("hetero_S6", "S6", LKH, ["src"], ["README.md"], 4, 0, "scout",
     "This project is the CPU scout island. It starts from original LKH-3 and owns 4 physical CPU cores, no GPU; it explores multi-core CPU search and provides CPU-side ideas to the GPU islands."),
]

for name, tag, up, subs, files, cpus, gpu, role, text in ISLANDS:
    task = dict(COMMON)
    opts = {"k": 12}
    if up == GPU:
        # The seed's high start counts can expose its known concurrency bug; the
        # official evaluation uses a safe count until the agent fixes it.
        opts["starts"] = 16
    task.update({
        "upstream": up,
        "src_subdirs": subs,
        "src_files": files,
        "resources": {"cpus": cpus, "gpu": gpu},
        "train_opts": opts,
        "prompt": GPU_PROMPT if up == GPU else LKH_PROMPT,
        "role": role,
        "island_text": text,
        "peers": [x[0] for x in ISLANDS if x[0] != name],
    })
    p = HERE / ("hetero_tsp_%s.json" % tag)
    p.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")
    print("wrote", p.name, "cpus=%d gpu=%d" % (cpus, gpu))
