# EpicCO

Framework of the paper **"EpicCO: Evolving Frontier Solvers for Combinatorial Optimization with LLM Agents"**.

## Enhanced solvers

Each solver produced by the framework has its own repository:

| Problem | Host solver | Repository |
|---|---|---|
| Capacitated Vehicle Routing | HGS-CVRP | [EpicCO-CVRP](https://github.com/ZHANG-NI/EpicCO-CVRP) |
| Job-Shop Scheduling | the tabu search of Li, Hao and Wu (HTSFP) | [EpicCO-JSSP](https://github.com/ZHANG-NI/EpicCO-JSSP) |
| Two-Dimensional Guillotine Bin Packing | GDRR | [EpicCO-BinPacking](https://github.com/ZHANG-NI/EpicCO-BinPacking) |
| Weighted Vertex Coloring | MCTS + RedLS | [EpicCO-VertexColoring](https://github.com/ZHANG-NI/EpicCO-VertexColoring) |
| Maximum-Weight Independent Set | CHILS | [EpicCO-IndependentSet](https://github.com/ZHANG-NI/EpicCO-IndependentSet) |
| Critical Node Detection | IRMS | [EpicCO-CriticalNodes](https://github.com/ZHANG-NI/EpicCO-CriticalNodes) |
| Glass Cutting | MBA* | [EpicCO-GlassCutting](https://github.com/ZHANG-NI/EpicCO-GlassCutting) |
| Last-Mile Routing | the first-ranked approach of the challenge | [EpicCO-LastMileRouting](https://github.com/ZHANG-NI/EpicCO-LastMileRouting) |

## Requirements

- Linux (x86-64), Python 3 (standard library only)
- [proot](https://proot-me.github.io/) for the sandbox, Slurm for the job scripts
- the compilers of the hosts: g++/gcc; a Rust toolchain for the bin-packing host
- the Claude Code command-line client. The paper's campaigns used `claude-opus-5-5` with Claude Code login
  credentials (override their location with `SE_CRED`). OpenCode Go uses the setup below.

## OpenCode Go

Set the campaign's `model` to `deepseek-v4.1-flash` in its task JSON or campaign options.
Provide the token through `SE_OPENCODE_GO_API_KEY` or set `SE_OPENCODE_GO_TOKEN_HELPER` to the path of
a private executable that prints the token on stdout. Keep the credential outside the checkout.
EpicCO uses the Claude Code Anthropic Messages endpoint at `https://opencode.ai/inference/go/anthropic`
and allows `opencode.ai` in the PRoot network configuration for these sessions.

## Running a campaign

The scripts expect the repository at `$SE_ROOT` (default `/opt/epicco`); this path also appears in the task files
and is replaced by `$SE_ROOT` when a campaign is created.

1. Edit `cluster/env.sh` and the `#SBATCH` lines of `cluster/*.sbatch` (`<partition>`, `<qos>`) for your cluster.
2. Put the starting version of the solver (the host's source, with the command-line interface that
   `framework/problems/<problem>.py` describes) where the task file expects it (`upstream` in `framework/tasks/<problem>_*.json`).
3. Create the development instances with the generator of the problem and the evaluation tools the plug-in
   `framework/problems/<problem>.py` names.
4. Start one job per agent, for example for the three agents of the vehicle-routing campaign:

   ```
   SE_PLAIN=1 SE_TASK=tasks/cvrp_isl3_G.json  sbatch -J lead   cluster/arm.sbatch cvrp_G3
   SE_PLAIN=1 SE_TASK=tasks/cvrp_isl3_S5.json sbatch -J scout1 cluster/arm.sbatch cvrp_S5
   SE_PLAIN=1 SE_TASK=tasks/cvrp_isl3_S6.json sbatch -J scout2 cluster/arm.sbatch cvrp_S6
   ```

   The header of `cluster/arm.sbatch` lists the options. Every evaluation, accepted version and migration is
   recorded in `camp/<name>/priv/ledger.jsonl`, the accepted versions in `camp/<name>/priv/versions/`.
5. Final test: `python3 framework/final_eval.py <spec.json>` (format in the file's header), then `framework/final_tables.py`.

## LKH-2 TSP baseline

The `tsp` plugin supports symmetric TSPLIB `EUC_2D` instances and native LKH tour files.
It checks that each node occurs exactly once and sums the rounded edge lengths, including the
return edge. If LKH reports a tour length, the checker verifies that value too.

Download the [official LKH-2.0.12 release archive](https://github.com/keldhelsgaun/LKH/releases/download/LKH-2.0.12/LKH-2.0.12.tgz)
and verify its published SHA-256 before extracting it into local storage.

```text
c012c1dcf662ee054f1b16722378223e5b4cbffecaccd451e75c62012d0d15ac  LKH-2.0.12.tgz
```

The [upstream terms](https://keldhelsgaun.github.io/LKH/LKH/) permit academic and non-commercial use
and reserve rights to the author. Keep the original archive, extracted source and built solver in
local research storage such as the ignored `common/tsp-baseline/` directory.

Use `"problem": "tsp"` in a [final evaluation spec](framework/final_eval.py) and point the arm's
`tree` at the extracted `LKH-2.0.12` directory. EpicCO copies `SRC` to a temporary directory
and runs `make -j2 -B CC=gcc` there. The reference build used GCC 11.4.0 and GNU Make 4.3,
with the upstream `TWO_LEVEL_TREE` and `-O3 -Wall -IINCLUDE -DTWO_LEVEL_TREE -g -flto=auto`
flags and `-lm` at link time.

For a short check, start a local worker with `python3 framework/pool.py <pool-dir>`, point the
spec's `pool` at that directory and run `python3 framework/final_eval.py <spec.json>`.
Use [eil51](https://comopt.ifi.uni-heidelberg.de/software/TSPLIB95/tsp/eil51.tsp.gz) and
[berlin52](https://comopt.ifi.uni-heidelberg.de/software/TSPLIB95/tsp/berlin52.tsp.gz) with
seed `1` and `time_scale` of `0.05` for a diagnostic budget of about one second. The plugin
writes a parameter file with `RUNS = 1`, the scaled limit and `TRACE_LEVEL = 1`. TSPLIB lists
optima of `426` and `7542` respectively. The evaluator records verified cost, elapsed wall
time, and process CPU time in `results.jsonl`.
See the [TSPLIB optimum list](https://comopt.ifi.uni-heidelberg.de/software/TSPLIB95/tsp/TSP-BEST.html).

## CUDA TSP candidates

Add at least one `CUDA/*.cu` file to an LKH-2 candidate tree. The TSP build links the C
objects from the existing `SRC/Makefile` with the CUDA objects and any C or C++ sources
in `CUDA/`. Compile units can share device functions through CUDA device linking. Use C
linkage for entry points called from LKH's C code. Put `nvcc` on the build PATH. The default
target is `sm_89` for the RTX 4060. Set `SE_CUDA_ARCH` to override it.

Start the pool with `SE_POOL_CUDA_DEVICE=<GPU UUID or ordinal> python3 framework/pool.py <pool-dir>`.
The Judge and final evaluator request a GPU for mixed builds and record the assigned device.
CPU-only builds still run on one CPU core with CUDA hidden. CUDA jobs also use one CPU core,
and the pool holds an exclusive CUDA lease across cooperating workers of the same user on the
host. Submit GPU work after a CUDA-enabled worker's heartbeat appears. The stock LKH-2 tree
continues to use its CPU build.

### CPU/GPU development smoke campaign

Use [the TSP smoke task](framework/tasks/tsp_lkh2_hetero_smoke.json) with the LKH archive and
two TSPLIB instances prepared as above. Set `SE_ROOT` to the checkout, bind the CUDA toolkit
with `SE_TOOLCHAIN` for the agent sandbox, and put its `bin` directory on the Judge's build
PATH (`SE_TOOLCHAIN_BIN`). Configure the OpenCode Go token helper and point `SE_POOL` at a
running CUDA-enabled pool.

```sh
python3 framework/setup_camp.py tsp-smoke framework/tasks/tsp_lkh2_hetero_smoke.json --no-fresh
python3 framework/judge.py "$SE_ROOT/camp/tsp-smoke" calib
python3 framework/drive.py "$SE_ROOT/camp/tsp-smoke"
```

The task uses DSF and the [heterogeneous development prompt](framework/prompts/enhance_tsp_hetero.md).
The agent compiles in its workspace and submits official runs through `ctl.py`. The existing
Judge controls evaluation and version acceptance, and `NOTES.md` carries findings across sessions.
Use a separate campaign and evaluation protocol for performance measurements.

## Formal TSP protocol

Run `python3 framework/prepare_tsp_experiment.py` with `SE_ROOT` set and `SE_POOL`
pointing to the intended local Pool. It downloads SHA-256-pinned TSPLIB files and prepares
10 development and 10 held-out instances, with two of each in bands 100–149, 150–249,
250–399, 400–599, and 600–1000. Initialize development with
`python3 framework/setup_camp.py tsp-dev framework/tasks/tsp_lkh2_formal.json --no-fresh`.
Keep `common/tsp-baseline/t06/test/final-spec.json` and its outputs operator-only. Use that
spec with `final_eval.py` after selecting the solver. The development campaign sees only the
development split and uses different seeds.

Judge and `final_eval` both supervise the solver from immediately before launch with
a monotonic deadline of `T(n) = 0.4 * n` wall seconds. Solver and CUDA startup, transfers,
and computation count. Compilation and time awaiting a CPU/GPU slot are outside the clock.
The deadline stops the solver even if its native CPU-time budget remains. The supervisor samples
complete tour files roughly every 50 ms and timestamps the observed bytes. The evaluator
rechecks legality and cost. It uses the best verified tour observed by the deadline, including
on a budget stop, and ignores solver-reported timestamps and filesystem mtime as timing evidence.
Publish improving tours promptly to `OUTPUT_TOUR_FILE`. The recorded time is when the evaluator
saw the tour, subject to sampling and OS scheduling resolution. A crash or missing valid tour
fails the run. Use fresh output directories for changes to the timing protocol or budget.
Diagnostic runs can use `time_scale`. Formal runs use its default of one.

Use `ctl.py eval dev "<note>"` for a quick screen on the existing development subset
at the regular per-instance budgets, then `eval full` for promising candidates. The
development-selection gate remeasures both solvers on matching instances and seeds.
It needs at least eight instances with three paired seeds each. The quality route
requires a favorable overall mean and uses the median paired cost change as each
instance's vote. The speed route requires no paired final cost regression and votes
on time to the committed solver's final cost. A paired time difference needs to be
at least 100 ms and 5% to count in either direction. An instance casts a directional
speed vote when a strict majority of its seeds agree. Each route uses an exact
one-sided sign test at 0.025, excludes ties, and requires at least six directional
votes. Judge exports per-pair goal times. Development votes guide version selection.
Statistical claims use a separate analysis of the frozen solvers on held-out
results, which include verified curves and time to the published reference when
configured.

The local Pool uses one logical CPU per available physical core. Reserve the Agent's
CPU cores and their SMT siblings using Pool affinity or `SE_POOL_EXCLUDE`. Set
`SE_POOL_CUDA_DEVICE` for the existing exclusive GPU scheduling.

## Citation

If you find our solvers or code useful in your research, you can cite our work as follows:

```bibtex
@misc{zhang2026epiccoevolvingfrontiersolvers,
    title={EpicCO: Evolving Frontier Solvers for Combinatorial Optimization with LLM Agents},
    author={Ni Zhang and Kuan Xu and Zhiguang Cao},
    year={2026},
    eprint={2612.02477},
    archivePrefix={arXiv},
    primaryClass={cs.NE},
    url={https://arxiv.org/abs/2612.02477}
}
```
