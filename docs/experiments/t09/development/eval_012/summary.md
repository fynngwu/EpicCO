# eval_012  suite=full  tree=b0f23f3cca4cc57d  committed=v0  (30 instance/seed rows, 60 new solver runs, 684.4s after build)

| | this tree | committed v0 |
|---|---|---|
| training benchmark: mean gap to best-known (%) | 0.0002 | 0.0183 |
| training benchmark: instances at best-known | 27 / 30 | 25 / 30 |
| failed runs (infeasible / over time / crash) | 0 | 0 |

| group | size band | runs | this tree gap % | committed gap % |
|---|---|---|---|---|
| train | 1: n<150 | 6 | 0.0000 | 0.0000 |
| train | 2: 150<=n<318 | 9 | 0.0000 | 0.0000 |
| train | 3: 318<=n<442 | 6 | 0.0000 | 0.0904 |
| train | 4: n>=442 | 9 | 0.0007 | 0.0007 |

Per-instance table: runs/eval_012/per_instance.tsv ; solver logs: runs/eval_012/logs/

Original solver on the same instances: training mean gap 0.0183%, at the reference 25 / 30.

development comparison on 10 instances: quality 1 wins, 0 losses, 9 ties (p=0.5 without ties), speed 2 wins, 0 losses, 8 ties (p=0.25 without ties), complete paired seeds=True, no final cost regression=True, common targets reached=True

Commit gate: not passed (development comparison on 10 instances: quality 1 wins, 0 losses, 9 ties (p=0.5 without ties), speed 2 wins, 0 losses, 8 ties (p=0.25 without ties), complete paired seeds=True, no final cost regression=True, common targets reached=True)
