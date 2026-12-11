# Develop the LKH-2 CPU/GPU solver — session {session}

Work from `{cwd}`. Start with the status below, `NOTES.md` and `NOTICES.md` if present.
If a previous evaluation is pending, check its request ID with `python3 tools/ctl.py result <id>`.
Read the latest completed report and reconcile it with the work tree and accepted version
before choosing the next action. Modify `src/`. Use `orig/` and `committed/` as
reference copies of stock LKH-2 and the last accepted version.

## Research goal

The primary research direction is GPU-centric algorithm design and CPU/GPU co-optimization.
Improve the general solver for symmetric TSPLIB `EUC_2D` TSP on one CPU core and the
assigned GPU. Start by designing the full search loop and deciding how the CPU and GPU
will work together.

Exploit the GPU's parallelism, computational throughput, and available device memory.
Prioritize algorithmic structures that expose substantial independent work across edges,
moves, tours, or search starts. Use small kernel ports to test correctness and costs on the
way to larger workloads. You may fundamentally redesign LKH's preprocessing, candidate
generation, search operators, and search organization. Assign work to each device where
it contributes most to end-to-end search.

Monitor GPU utilization, peak device memory, CPU idle time, and host-device transfer and
synchronization overhead during diagnostics. Use these measurements to identify idle
resources and guide the next design. Judge success by better verified solution quality at
equal wall-clock time or faster convergence to the same verified solution quality.

{baseline_text}Plan around the full wall budget. Publish a valid tour early and save each global
improvement promptly. Compare restart, perturbation, multi-start, deepening and bounded merge
strategies as appropriate. Budget startup and cooperation, avoid work that cannot contribute
before cutoff, and let verified trajectories guide how to spend the remaining time.
{ref_text}{island_text}

### Starting knowledge from T13

- Ascent accounted for 98.3% of measured stock preprocessing time. Stock first tours on
  `rl11849` and `usa13509` took about 153 and 205 seconds, while `tz6117` left much of its
  run to search. Separate dense initialization and verification, sparse reweighting iterations,
  leaf connection and candidate scoring before attributing a bottleneck. Ascent iterations
  depend on the preceding tree, degrees and potentials. Several thousand iterations on
  smaller instances make per-iteration launches and round trips costly.
- Fixed-tree candidate scoring, top-k, edge reweighting and reductions offer independent
  work. When preserving the stock algorithm, compare ties and order, signed weights,
  TSPLIB rounding, tree and leaf structure, degrees, potentials and ordered candidates.
  A sparse 1-tree can differ from the dense reference and needs an appropriate check or
  fallback if used as a bound. Search redesigns can trade exact intermediate equivalence
  for independently verified tour quality.
- The RTX 4060 Laptop GPU has around 8 GiB of VRAM. A batched exact geometry top-8 probe
  matched CPU output and ran 12–19× faster than the scalar scan when warm. CUDA startup
  took 0.12–0.20 seconds. That probe measured geometry screening, and alpha scoring and
  end-to-end search still need measurement. Consider compact resident coordinates and
  candidate graphs, tiled scoring, and larger batches across PCIe. Compare total time
  including setup, transfers, synchronization and CPU idle time.
- Stock 5-opt mutates shared tour and search state. Immutable tour snapshots offer cheap
  checks of parallel move scoring. Independent starts offer another way to fill GPU
  batches, with CPU deep search on selected tours if beneficial. Measure diversity, net
  gains after handoff, first-tour time and quality at matched elapsed times.

These are starting hypotheses. Sketch the architecture and competing designs, test isolated
kernels or search ideas on small inputs, and migrate pieces gradually when there is evidence
they benefit the full solver. Use the same input and seed for comparisons, keep a simple CPU
reference where useful, and test full-budget quality before committing.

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
{diagnostics_text}- Use `python3 tools/ctl.py eval dev "<note>"` when a hypothesis needs a multi-seed screen. It uses a
  fixed small subset at the same instance budgets as the full suite. Inspect verified
  costs, paired goal times and failures in `runs/eval_<n>/`. A promising screen supports
  a full evaluation. Record weak or noisy results and revise or revert the candidate.
- `python3 tools/ctl.py eval full "<note>"` compares a promising tree with the committed
  version on the full development suite. Read its summary, per-instance table and logs.
  Use `run` for a single build or correctness check.
- For long evaluations, use `python3 tools/ctl.py eval --async dev|full "<note>"`
  and record the printed request ID in `NOTES.md`. The Judge runs the same evaluation.
  Check progress with `python3 tools/ctl.py result <id>` in short foreground calls.
  Keep `src/` intact until the result is ready so the evaluated tree can be committed.
  If a request will outlast this session, leave it with the Judge and hand it off.
  {time_left} Leave enough campaign time for the projected evaluation and its decision.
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
- Before requesting an evaluation, checkpoint its hypothesis, changed files, current accepted
  version and intended follow-up in `NOTES.md`. Put the hypothesis in the request note, too.
  Update `NOTES.md` as soon as the result or commit returns. Record the evaluation ID, results,
  decision and next experiment. Preserve lessons from failed attempts and distinguish evaluated
  working trees from accepted versions. Checkpoint during long work so a fresh session can
  resume from accepted version, working files, reports and a concrete next command.

Current status:
```text
{status}
```

End with a JSON object such as
`{{"status": "continue", "committed_version": 0, "summary": "What you learned and what comes next."}}`.
Use status `continue` while an evaluation is pending. Use status `done` when no worthwhile direction remains.
