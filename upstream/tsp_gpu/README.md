# tsp_gpu — GPU-parallel iterated local search seed

This is the starting solver of the EpicCO-GPU-TSP campaign.  It is deliberately
small and readable, and it is a real GPU solver rather than a CPU program with a
GPU-shaped comment.

## Algorithm

1. Build a k-nearest-neighbour candidate list (default k = 12).
2. Build one nearest-neighbour tour and many double-bridge variants of it.
3. One CUDA block owns one complete tour.  The block runs best-improvement
   2-opt and Or-opt (segments of 1..3 cities) with candidate lists until it is
   locally optimal.  Move evaluation is parallel over cities; the best move is
   found by a shared-memory reduction; the reversal / rotation is applied by the
   whole block.
4. Each block keeps its best tour, perturbs it with a double bridge and runs the
   local search again.
5. The host launches rounds of that kernel until the wall-clock budget is spent,
   reads back only the per-block best costs, and copies the best tour when it
   improves.

Every block is independent, so no two simultaneous moves can corrupt a tour.

## Build

GPU (requires nvcc):

    nvcc -O3 -std=c++17 -arch=sm_70 -Xcompiler -O3 -o solver src/*.cu src/*.cpp -lm

CPU reference (same search, single thread; this is not a GPU result):

    g++ -O3 -DNDEBUG -std=c++17 -DCPU_ONLY -o solver src/*.cpp -lm

The EpicCO plugin `framework/problems/tsp.py` picks the first form when `nvcc`
is on PATH and the second otherwise.  Set `TSP_REQUIRE_GPU=1` to make a missing
nvcc a build failure instead of a silent CPU build.

## Run

    ./solver instance.tsp solution.tour -t 5 -seed 1 -progress solution.tour.PG.csv

`-cpu` forces the reference search inside a GPU build.  `-k`, `-starts` and
`-ils` expose the main parameters.

Distances on the GPU are computed in single precision and rounded to the
nearest integer.  The independent verifier recomputes them in double precision,
so a tour is always scored by the verifier, never by the solver's own report.

## License

MIT.  The design was informed by the published GPU TSP literature (candidate
lists, 2-opt/Or-opt, iterated local search, double bridge, conflict-free move
application).  No source code was copied from the NonCommercial multi-GPU k-opt
implementation or from LKH.
