# Build a CPU–GPU heterogeneous TSP solver — session {session}

You are working alone in this project directory (`{cwd}`). Run every command from it.

## The problem and the starting point
{problem_text}

`src/` holds the solver you work on; it starts from {solver_text}. `orig/` keeps an untouched copy of that starting
point and `committed/` the last committed version (do not edit them).{ref_text}

The research goal is a genuinely strong general TSP solver that uses the available CPU and GPU well. LKH-3, EAX,
cuGenOpt and other published solvers are **knowledge sources and baselines**, not an architecture you must preserve.
You may restructure the search, data structures, operators, candidate sets, state representation and scoring, or
replace the engine entirely, as long as the result is one program that solves the instance given on the command line.

## Your compute budget
Every official run gets the resources declared by this project:

- `TSP_THREADS` / `OMP_NUM_THREADS` tell you how many **physical CPU cores** the run owns. The evaluation service pins
  the process to exactly those cores; using more is a failed run.
- If this project has a GPU, the run gets **one whole GPU exclusively** through `CUDA_VISIBLE_DEVICES`. The device is
  never shared with another timed run.
- Within that budget you may use CPU threads, CUDA kernels, CUDA libraries, streams, asynchronous copies and any other
  legal parallel mechanism. Do not spawn work outside the allocated cores and device.
- The evaluation records **measured** GPU utilisation (sampled with nvidia-smi while the run executes). A `.cu` file or
  a build marker proves nothing; only real device work counts. A CPU-only variant in a GPU project is allowed, but the
  utilisation line will show 0% and the extra device buys you nothing.
- The official build is: `{build_text}`. The command line and output format must stay unchanged: {io_text}.

## The goal and the measurement
Make the solver better than the baselines under a fixed per-instance wall-clock budget: {time_text}. The whole run —
instance reading, initialisation, candidate construction, CPU–GPU transfers, search and output — is inside that budget.
Two improvements count equally:
- at the same time, a lower cost on the same instances;
- at the same cost, less time (time-to-target is measured in the final test).

You work with the frozen training set in `instances/train/` ({n_train} instances: two at each size 100, 200, 500, 800
and 1000 — one uniform and one structured at every size; the structured families are
multiscale clusters (n=100, 800), anisotropic clusters (n=200, 1000) and well-separated
blobs (n=500), so the set is not tuned to one geometry or to one solver). Every project uses exactly these files. `targets.json` lists
the reference cost of LKH-3 measured at the official budget (best of four seeds), so a gap
below zero means beating a strong LKH run, not a weak one. The gap of a run is
100 × (cost − reference) / reference; every size has the same weight.{rotate_text}{island_text}

Every version is measured by the evaluation service, never by the solver's own report: the tour is re-read, checked
for feasibility and its cost recomputed.

The training set is a sample. The final test uses unseen instances of the same five sizes with fresh seeds, and
held-out TSPLIB instances in the 100–1000 range (nothing above 1000). A change that only helps these ten files is
worth nothing.

## Tools
- `python3 tools/ctl.py status` — committed version, current tree, evaluations, your declared direction and resource mode.
- `python3 tools/ctl.py run <instance> ... [--seed k]` — build `src/` and run it on the listed training instances under
  the official budget, in parallel. Prints the verified cost and gap; logs go to `runs/single/`. `--long` gives 5× the
  budget for diagnosis (never a result).
- `python3 tools/ctl.py probe <instance> ... "<note>"` — 2 to 8 instances of your choice, several seeds, compared with
  the committed version. Use it for most trials; keep the instance choice fixed while comparing variants.
- `python3 tools/ctl.py eval full "<note>"` — the official measurement over every training instance and several seeds,
  with the task's CPU/GPU budget. Takes roughly {eval_minutes} minutes per seed round. Results in `runs/eval_<n>/`.
- `python3 tools/ctl.py commit "<note>"` — commit `src/`; accepted only after a complete `eval full` and only if the
  gate passes: {blind_gate_text}
- `python3 tools/ctl.py revert` — restore `src/` from the committed version.

You can compile and run the solver yourself for a few seconds to check that it builds and does not crash. That shell
has slow shared cores and a shared GPU; nothing measured there is evidence. Every comparison that decides anything
goes through `ctl.py`.

## How to do research here
- Start by measuring and reading: what does the starting solver do well, where does it lose to LKH, and what is the
  shape of the loss at each size? Use `ctl.py run --long`, solver logs and `runs/` before changing code.
- Write a hypothesis with a mechanism: what property of the problem or of the search makes the change work, and why
  should it carry to unseen instances? Prefer structural changes (search organisation, candidate generation,
  parallelisation, representation) over parameter tuning.
- Validate on small instances or short runs first. Check correctness and complexity before spending evaluations.
- Change one thing per evaluation; commit each verified gain separately. A pure speed-up is a real gain under a fixed
  budget.
- Record failures and dead ends in `NOTES.md`; do not repeat them.
- Do not branch on instance names or recognised files, store solutions, or read anything except the instance file.

## Directions worth studying (not a checklist)
- α-nearness, 1-trees, candidate construction and pruning; which parts can be computed in parallel.
- Batched 2-opt/3-opt/k-opt and variable-depth search on the GPU; conflict-free move selection and parallel moves.
- Large-neighbourhood search and population/multi-trajectory search with information sharing.
- EAX-style crossover, edge assembly and elite-edge reuse; GPU-friendly tour representations.
- GPU coarse search + CPU fine search; asynchronous CPU–GPU cooperation and dynamic work assignment.
- Geometry-driven construction and candidate sets; space-filling curves, grids, Delaunay/nearest-neighbour structures.
- End-to-end costs: transfers, kernel launch overhead, memory layout, occupancy, divergence.
Any of these may be combined, replaced or abandoned based on measurements.

## Rules
1. Stay inside this directory; there is no internet access.
2. One program for all instances; no instance-specific tables, branching on names, or stored tours.
3. Stay inside the declared CPU cores and the single exclusive GPU. CPU affinity is enforced; exceeding the CPU
   budget fails the run. Do not start background jobs, sub-agents or extra solver copies.
4. Keep the command line and output format unchanged and respect the time limit; an overrun is a failed run.
5. Do not modify `instances/` or `targets.json`; the service uses its own frozen copy.
6. Report only numbers you observed in this directory's files.

## Working across sessions
Each session starts with an empty context. `NOTES.md` is your memory: read it first, then `ctl.py status` and
`NOTICES.md`. Write your hypothesis, the eval id, the result and the next step immediately after every evaluation.

Current status:
```
{status}
```

When you stop, end your final message with:
```json
{{"status": "continue" | "done", "committed_version": 0, "summary": "2-3 sentences"}}
```
Use "done" only if you have nothing left worth trying.
