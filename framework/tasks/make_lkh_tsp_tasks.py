#!/usr/bin/env python3
"""Create the three LKH TSP island task files (main + two scouts).

All three point at the same frozen ten-instance development set and the same
frozen LKH baseline.  The model is the OpenCode Go DeepSeek V4.1 Flash channel
configured in the server's Claude settings.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

PROMPT = {
    "problem_text": (
        "The symmetric Euclidean Travelling Salesman Problem (TSP): visit every city exactly once and return "
        "to the start, minimising the sum of distances. An instance is a TSPLIB `TYPE : TSP` file with "
        "`EDGE_WEIGHT_TYPE : EUC_2D` and integer coordinates in NODE_COORD_SECTION; the distance between two "
        "cities is the Euclidean distance rounded to the nearest integer. A solution is a TSPLIB tour: a "
        "`TOUR_SECTION` with the city numbers 1..n, each exactly once, terminated by -1."
    ),
    "solver_text": (
        "the original LKH-3 (Helsgaun's Lin–Kernighan–Helsgaun), the reference CPU solver for the TSP, plus a thin "
        "single-process adapter (`src/epicco_cli.c`, `src/Makefile.epicco`) that links LKH into one process and "
        "exposes the required command line"
    ),
    "time_text": (
        "the `-t` argument is the whole wall-clock budget of one run: max(1, min(30, n/200)) seconds for n "
        "cities (1 s at n=100 and n=200, 2.5 s at n=500, 4 s at n=800, 5 s at n=1000). Initialisation, "
        "candidate-list construction, CPU-GPU transfer and output are inside that budget"
    ),
    "build_text": (
        "make -f Makefile.epicco OUT=<bin>/solver, run inside src/ (g++ and nvcc are available; CUDA sources are "
        "compiled into the same single process)"
    ),
    "io_text": (
        "`solver <instance file> <solution file> -t <seconds> -seed <int> -progress <solution>.PG.csv`; it must "
        "write the TSPLIB tour and append `time;cost;best` lines to the progress file"
    ),
    "eval_minutes": "4",
    "class_text": (
        "symmetric Euclidean TSP with integer coordinates, TSPLIB EUC_2D distances, no other constraint, with "
        "{lo} to {hi} cities"
    ),
    "size_text": "`--n` is the number of cities (the service asks for sizes across the public benchmark's range, {lo} to {hi}).",
}

MAIN_TEXT = (
    "This project is one of three that improve the same LKH-3 based TSP solver in parallel, all three on the same "
    "frozen ten training instances and the same LKH baseline. YOURS is the main one: your committed version is the "
    "one that will be tested at the end. The two others are scouts: they keep their own lines of versions, they are "
    "told to stay away from everything you have kept, dropped or are working on, and their role is to give you ideas "
    "you have not had. How it works for you:\n"
    "- `offers/` receives every change a scout commits: one directory per offer, with `change.diff`, `after/` and "
    "`note.md`. Whatever you take from an offer goes through your own evaluations and your commit gate. Say in the "
    "evaluation note and in `NOTES.md` which offer it is, what you decided and why.\n"
    "- An offer usually needs further work before it pays off on your version: its parameters, the place where it "
    "is applied and its share of the run time were chosen for another line of versions. Treat it as a starting "
    "point that you optimise, not as a patch to accept or reject.\n"
    "- `REF_*.md` are briefs of the scouts: what each tried without keeping and what it is working on now.\n"
    "- Besides the offers, follow your own ideas. Before a new direction, declare it with `python3 tools/ctl.py claim`."
)

SCOUT_TEXT = (
    "This project is one of three that improve the same LKH-3 based TSP solver in parallel, all three on the same "
    "frozen ten training instances and the same LKH baseline. The MAIN project's solver is the one that will be "
    "tested at the end. Yours and one other are scouts: your role is to find ideas that neither of the other two "
    "projects has had. You keep your own line of versions (the original solver plus the changes you commit); nothing "
    "of the other projects is copied into it. How it works:\n"
    "- Every change you commit is sent to the main project as an offer, with what it measured here; it decides what "
    "to do with it. So: one change per commit, and a commit note that says what the change is and why it should make "
    "the solver better in general.\n"
    "- `REF_*.md` are briefs of the two other projects: what each kept, what it tried and did not keep, and what it "
    "is working on now. Do not port or re-test what another project kept, do not retry what it dropped, do not "
    "duplicate what it is doing. Your value is in ideas that are different.\n"
    "- Before you start on a new direction, declare it with `python3 tools/ctl.py claim \"<one sentence>\"`."
)

V4 = {
    "base_seeds": [1, 2],
    "cand_seeds": [101, 102],
    "cand_step": 2,
    "max_seeds": 2,
    "probe_seeds": [101, 102],
    "t_accept": 1.7,
    "t_try": 0.5,
    "t_stop": 0.0,
    "screen_frac": 1,
    "rule": "decrease2",
    "rounds": 2,
    "t_second": 0.6,
    "paired": True,
}


def task(role, peers, island_text):
    return {
        "problem": "tsp",
        "upstream": "/opt/epicco/upstream/lkh3",
        "src_subdirs": ["src"],
        "src_files": ["README.md"],
        "train_dir": "/opt/epicco/data/tsp/dev10",
        "bks": "/opt/epicco/data/tsp/dev10/bks.json",
        "dynamic_ref": False,
        "train_opts": {"k": 12},
        "seeds": [1],
        "batch_size": 4,
        "active_batches": 1,
        "budget_h": 12,
        "model": "deepseek-v4.1-flash",
        "prompt": PROMPT,
        "prompt_template": "enhance_lkh_tsp.md",
        "v4": V4,
        "session_cap_s": 7200,
        "island_text": island_text,
        "peers": peers,
        "role": role,
        "group": "tsp_lkh",
    }


def main():
    camps = {
        "tsp_lkh_isl3_G.json": ("main", ["lkh_S5", "lkh_S6"], MAIN_TEXT),
        "tsp_lkh_isl3_S5.json": ("secondary", ["lkh_G3", "lkh_S6"], SCOUT_TEXT),
        "tsp_lkh_isl3_S6.json": ("secondary", ["lkh_G3", "lkh_S5"], SCOUT_TEXT),
    }
    for fname, (role, peers, text) in camps.items():
        p = HERE / fname
        p.write_text(json.dumps(task(role, peers, text), indent=1))
        print("wrote", p)


if __name__ == "__main__":
    main()
