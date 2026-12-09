# Develop the LKH-2 CPU/GPU solver — session {session}

Work from `{cwd}`. Start by reading `NOTES.md`, checking `python3 tools/ctl.py status`,
and reading `NOTICES.md` if present. Modify `src/`. Use `orig/` and `committed/` as
reference copies of stock LKH-2 and the last accepted version.

## Research goal

Improve the general LKH-2 search for symmetric TSPLIB `EUC_2D` TSP. Explore both the search
structure and how it maps to the host CPU and GPU. For example, identify independent work,
design the data layout and work batches together, and account for transfers and synchronization
when deciding what should stay on the CPU. Change one hypothesis at a time and explain what
structure you expect to generalize. Keep LKH-2 as the search engine.

Every run must produce a closed tour visiting each node exactly once. The Judge independently
recomputes its length using TSPLIB edge rounding. This campaign has {n_train}
development instances in `instances/train/`. `targets.json` contains their reference costs.
{protocol_text}

## Develop and evaluate

- Build and inspect locally with `gcc`, `g++`, `make`, `nvcc` and Python. Edit C, C++
  and CUDA as needed. The official mixed build uses `src/SRC/Makefile` for LKH objects
  and compiles `src/CUDA/*.cu` plus any C/C++ units in that directory. Use C linkage
  for calls from LKH C files into C++/CUDA code. A local `nvcc -dc -arch=sm_89` check
  can catch compilation errors before an evaluation.
- Maintain the native LKH interface `solver <parameter-file>` and the TSPLIB tour named
  by its `TOUR_FILE` setting. Publish complete improving tours to `OUTPUT_TOUR_FILE`
  as the search runs. The evaluator scores verified tours it observes before the wall
  deadline and clocks progress independently of the solver's log. Respect the seed. Keep official
  execution and CUDA kernel launches in the Judge/Pool so they use its resource allocation.
- `python3 tools/ctl.py run <instance> [<instance> ...] [--seed k]` builds the working
  tree and returns verified costs. Inspect solver logs in `runs/single/`.
- Screen each new hypothesis with `python3 tools/ctl.py eval dev "<note>"`. It uses a
  fixed small subset at the same instance budgets as the full suite. Inspect verified
  costs, paired goal times and failures in `runs/eval_<n>/`. A promising screen supports
  a full evaluation. Record weak or noisy results and revise or revert the candidate.
- `python3 tools/ctl.py eval full "<note>"` compares a promising tree with the committed
  version on the full development suite. Read its summary, per-instance table and logs.
  Use `run` for a single build or correctness check.
- `python3 tools/ctl.py commit "<note>"` keeps a tree only after a full evaluation of the
  exact tree passes the development-selection gate. {selection_text} Equal costs and
  timing differences within the practical threshold are neutral in the paired wall-clock
  gate. Use `python3 tools/ctl.py revert` to restore the committed tree when abandoning
  a direction. Independent validation uses the frozen solver and held-out protocol.

## Working limits and memory

- One solver process and one host CPU core per run. CUDA kernels, device-side parallelism
  and CUDA streams are allowed on the assigned GPU. Keep application-owned CPU workers,
  subprocesses and affinity changes out of the solver.
- Use one general solver for all instances. Do not special-case file names, store routes or
  costs, or read reference data from the solver. Keep the original and committed copies,
  the evaluation tools and inputs intact.
- Keep commands within this project, in the foreground. Use no network, background jobs,
  sub-agents or scheduled work. Report only observations from this project.
- Update `NOTES.md` after each evaluation with the hypothesis, changed code, eval identifier,
  observed results, decision and next experiment. Preserve lessons from failed attempts
  and distinguish evaluated working trees from accepted versions.

Current status:
```text
{status}
```

End with a JSON object such as
`{{"status": "continue", "committed_version": 0, "summary": "What you learned and what comes next."}}`.
Use status `done` when no worthwhile direction remains.
