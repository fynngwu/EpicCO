# LKH-3 seed for EpicCO

`src/` is assembled by `setup.sh` from an LKH-3 source tree (Helsgaun's
Lin–Kernighan–Helsgaun) plus `adapter/epicco_cli.c`.  The adapter links LKH
into one process (`-Dmain=LKH_main`) and exposes the command-line contract the
EpicCO TSP plug-in expects, so the solver stays single-threaded and
single-process as the judge requires.

```
./setup.sh /path/to/LKH-3          # creates src/
make -C src -f Makefile.epicco OUT=./solver
./solver instance.tsp out.tour -t 5 -seed 1 -progress out.tour.PG.csv
```

The adapter maps `-k` to `MAX_CANDIDATES`, passes any `-key value` pair through
as an LKH parameter (`MAX_TRIALS`, `MOVE_TYPE`, ...), sets `RUNS` high and lets
`TIME_LIMIT` stop the run, so the full per-instance budget is used.

LKH-3 is distributed by its author for research use only; its sources are not
redistributed here.  Run `setup.sh` with a tree you obtained yourself.
