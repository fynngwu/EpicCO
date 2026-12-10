# T11 公开补充数据

以下候选与 T11 使用同一种边权规则。原始文件须为对称 `TYPE=TSP`、`EDGE_WEIGHT_TYPE=EUC_2D`，节点数须在 1,000 至 20,000 之间。按原始坐标逐边取最近整数后累加闭合巡回的长度。纳入时保留原文件、来源和 SHA-256，并按每个实例自己的参考值计算相对差距。重复坐标仍保留原节点编号。[DIMACS 格式说明](https://archive.dimacs.rutgers.edu/Challenges/TSP/download.html) · [T11 筛选口径](../T11-report.zh-CN.md)

## 数据来源

| 数据集 | 对 T11 的用途 | 官方入口 |
| --- | --- | --- |
| Waterloo National | 真实地理点集，按发布的平面坐标以 `EUC_2D` 计费。部分实例含同坐标节点。个别索引条目仍显示历史差距，参考值取解题状态表中已闭合的上下界。 | [实例索引](https://www.math.uwaterloo.ca/tsp/world/countries.html) · [解题状态](https://www.math.uwaterloo.ca/tsp/world/summary.html) |
| Waterloo / Bonn VLSI | 芯片设计点集，提供地理点集以外的布局。状态表同时列出最好巡回和 Concorde 验证的下界。 | [实例索引](https://www.math.uwaterloo.ca/tsp/vlsi/) · [全量包](https://www.math.uwaterloo.ca/tsp/vlsi/vlsi_tsp.tgz) · [解题状态](https://www.math.uwaterloo.ca/tsp/vlsi/summary.html) |
| Rutgers DIMACS | `E` 是均匀随机点，`C` 是随机聚类点，`M` 是距离矩阵。官方样例包直接提供 `E1k.1` 和 `C1k.1`，其已证最优值分别为 22,985,695 和 11,376,735。其余指定种子可按生成器包的 README 复现。`E3k.*`、`C3k.*` 实际各有 3,162 个节点并有最优值。`E10k.*`、`C10k.*` 在挑战档案中只列 Held–Karp 下界。 | [下载说明](https://archive.dimacs.rutgers.edu/Challenges/TSP/download.html) · [样例 ZIP](https://archive.dimacs.rutgers.edu/Challenges/TSP/sample.zip) · [生成器 TAR](https://archive.dimacs.rutgers.edu/Challenges/TSP/codes.tar) · [下界与最优值](https://archive.dimacs.rutgers.edu/Challenges/TSP/opts.html) |

## 有已证最优值的候补

已下载下表原始 `.tsp` 文件，逐一核对文件头和坐标行数。最优值取 Waterloo 状态表中上下界一致的条目。[National 最优值](https://www.math.uwaterloo.ca/tsp/world/summary.html) · [VLSI 最优值](https://www.math.uwaterloo.ca/tsp/vlsi/summary.html)

| 实例 | 来源 | 节点 | 已证最优值 | 官方直链 |
| --- | --- | ---: | ---: | --- |
| `ca4663` | National，加拿大 | 4,663 | 1,290,319 | [ca4663.tsp](https://www.math.uwaterloo.ca/tsp/world/ca4663.tsp) |
| `fea5557` | VLSI | 5,557 | 15,445 | [fea5557.tsp](https://www.math.uwaterloo.ca/tsp/vlsi/fea5557.tsp) |
| `tz6117` | National，坦桑尼亚 | 6,117 | 394,718 | [tz6117.tsp](https://www.math.uwaterloo.ca/tsp/world/tz6117.tsp) |
| `xsc6880` | VLSI | 6,880 | 21,535 | [xsc6880.tsp](https://www.math.uwaterloo.ca/tsp/vlsi/xsc6880.tsp) |
| `pm8079` | National，巴拿马 | 8,079 | 114,855 | [pm8079.tsp](https://www.math.uwaterloo.ca/tsp/world/pm8079.tsp) |
| `ida8197` | VLSI | 8,197 | 22,338 | [ida8197.tsp](https://www.math.uwaterloo.ca/tsp/vlsi/ida8197.tsp) |
| `gr9882` | National，希腊 | 9,882 | 300,899 | [gr9882.tsp](https://www.math.uwaterloo.ca/tsp/world/gr9882.tsp) |
| `xmc10150` | VLSI | 10,150 | 28,387 | [xmc10150.tsp](https://www.math.uwaterloo.ca/tsp/vlsi/xmc10150.tsp) |
| `fi10639` | National，芬兰 | 10,639 | 520,527 | [fi10639.tsp](https://www.math.uwaterloo.ca/tsp/world/fi10639.tsp) |

可用 `ca4663`、`fea5557`、`tz6117`、`xsc6880`、`gr9882` 和 `xmc10150` 覆盖三个相近规模段的地理和芯片点集。`pm8079` 的 8,079 个节点对应 4,951 个不同坐标，可用于覆盖重复坐标。若需要接近范围上端的已证最优实例，意大利 `it16862` 的最优值为 557,315。候补顺序依据来源和规模，难度按 T11 同一预算与种子规则实测判定。[National 点集索引](https://www.math.uwaterloo.ca/tsp/world/countries.html) · [it16862.tsp](https://www.math.uwaterloo.ca/tsp/world/it16862.tsp) · [National 解题状态](https://www.math.uwaterloo.ca/tsp/world/summary.html)

## 参考值的解释

参考值为已证最优值 `OPT` 时，`100 × (巡回成本 − OPT) / OPT` 给出相对最优差距。参考值为公开最好巡回 `BKS` 时，用同一公式得到相对记录差距，并记录其来源和日期。零表示追平记录，负值表示找到更短的有效巡回。若还有已核验的正下界 `LB`，`100 × (巡回成本 − LB) / LB` 给出相对最优差距的上限。T11 的正最优差距判据适用于有 `OPT` 的实例。[T11 难例规则](../T11-report.zh-CN.md) · [Waterloo 对上下界的定义](https://math.uwaterloo.ca/tsp/vlsi/summary.html)

例如官方状态表给 `xrb14233` 的 `LB` 为 45,450，`BKS` 为 45,462。取得 45,462 表示追平该表的公开记录，相对最优差距至多约 0.0264%。DIMACS 的 `E10k.0` 和 `C10k.0` 可作为 10,000 节点分布对照，成绩可对照挑战发布的精确 Held–Karp 小数下界。[xrb14233.tsp](https://www.math.uwaterloo.ca/tsp/vlsi/xrb14233.tsp) · [VLSI 解题状态](https://math.uwaterloo.ca/tsp/vlsi/summary.html) · [DIMACS 下界原表](https://archive.dimacs.rutgers.edu/Challenges/TSP/bounds)
