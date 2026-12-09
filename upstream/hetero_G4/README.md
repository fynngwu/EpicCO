# G4 — 4 CPU cores + 1 exclusive GPU, heterogeneous starting point

This island starts from a correctness-verified LKH-3 CPU solver (`src/`) and the
fixed CUDA iterated-local-search reference (`gpu_ref/`).  It owns **4 physical
CPU cores and one exclusive GPU** for every timed run.  The starting solver is
CPU-only LKH; using the GPU well is the research problem, not a given.

## What is verified in the starting point

* `src/` is LKH-3 plus the EpicCO adapter (`epicco_cli.c`, `Makefile.epicco`).
  It builds to `bin/solver`, runs one process, writes the tour and a monotone
  anytime progress file, and is verified by `framework/problems/tsp.py`.
* `gpu_ref/` is the CUDA ILS seed fixed during preparation: one block per tour,
  candidate-list 2-opt and Or-opt, double-bridge perturbation, a device-wide
  absolute deadline, single-writer `update_best`, and a shared-buffer reversal
  so parallel move application cannot corrupt a tour.  It was validated on
  starts 16/32/64/128/256 over all five sizes (120/120 and 40/40 valid tours).
  It is a reference, not a required architecture.

## Build contract

The judge runs `bash src/build.sh <outdir>` if it exists, otherwise
`make -C src -f Makefile.epicco OUT=<outdir>/solver`.  A build that uses CUDA
must produce an executable named `solver` in `<outdir>` and may write
`<outdir>/USE_GPU` (the plugin writes it for `src/*.cu`; `build.sh` should do it
itself).  `nvcc` is on `PATH`; `TSP_ARCH` carries the device architecture.

## Run contract

    solver INSTANCE.tsp TOUR -t SECONDS -seed N -progress TOUR.PG.csv [-k K]

`-t` is the whole end-to-end budget `T(n) = 0.4*n` seconds (n=100 → 40 s,
n=1000 → 400 s).  The progress file must contain `t;cost` lines, nondecreasing
time, best-so-far nonincreasing cost, ending at the cost of the written tour.
The tour is always rescored by the verifier.

## Research directions (references, not a checklist)

CPU high-quality construction + GPU batch local search; GPU-parallel
exploration with CPU variable-depth refinement; elite sharing between a small
CPU population and many GPU trajectories; batched neighbourhood evaluation;
asynchronous CPU–GPU exchange.  A macro-level redesign is allowed.  Do not
reduce the problem to LKH parameter tuning, loop-level optimisation or a
literal port of the CPU loop.
