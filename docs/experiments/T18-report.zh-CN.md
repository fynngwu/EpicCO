# T18 三岛 12 小时自主 TSP 研发

北京时间 **2026-12-11 12:55:50** 启动，**2026-12-12 00:55:50** 截止。三岛均从原版 LKH-2.0.12 v0（`a437b328f0d0838b`）出发。主岛冻结版本为 **v1**，树指纹 `795d328643b2d1d7`。

研发框架提交 `32111bce3afe43c6a877909939f7563d0ceb7fd8`。沿用 T17 的 5 个 4,000 节点开发实例、30 秒端到端求解预算、两阶段配对 Judge 与版本缓存。G、S1、S2 的独立 Pool 分别使用 4、2、2 个物理核槽，GPU 通过既有锁协调两个私有 MPS 槽。

## 三岛迭代与贡献

| 岛 | 会话 | 候选评估 | 完整评估 | 本岛接受 | 同步主岛 | 冻结版本 | 归档 CUDA 求解 | 归档 CPU 核秒 |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| G | 7 | 5 | 2 | 1 | 0 | v1 `795d328643b2d1d7` | 29 | 1998.4 |
| S1 | 9 | 4 | 2 | 2 | 1 | v3 `c8902325256f1128` | 0 | 1857.3 |
| S2 | 7 | 4 | 2 | 0 | 1 | v1 `795d328643b2d1d7` | 26 | 1412.8 |

会话与评估次数分别取 Drive 和 Judge 的落盘记录。资源计数来自各岛本地归档的作业。

### G

- v1（2026-12-11 23:24:47，speed）成本配对差 +0.0000%，同成本时间配对差 -4.6150%。实验记录「offer S1_v1: vDSO CLOCK_MONOTONIC GetTime, inlined Forbidden/IsCommonEdge, 2% end-game reserve, WriteTour keeps previous tour on failed fopen. eval_005 full: cost +0.0000% (all pairs identical), paired time to the committed final cost -4.62% (t -2.11). Native LKH interface unchanged.」。

该岛在方向板记录了 4 项声明，最后一项为「Use the committed v1 time base to test early-convergence levers: INITIAL_TOUR_ALGORITHM and candidate-set variants at the judge's parameter shape」。

### S1

- v1（2026-12-11 20:13:27，speed）成本配对差 -0.0000%，同成本时间配对差 -15.3477%。实验记录「Execution-efficiency pass (speed): CLOCK_MONOTONIC vDSO clock instead of 1.1M getrusage syscalls per run (removes 3.8s kernel CPU), inlined the 894M-call IsCommonEdge and 215M-call Forbidden predicates, and reserved 4% of the total budget for the end-game so the run-tour merge and final tour write complete inside the caller's wall deadline. Eval full 1796990954739276472_1007798: every paired final cost preserved (1 instance 0.00001% better), same cost reached 15.3% sooner (t=-7.02), 0 failed runs.」。
- v3（2026-12-12 00:45:11，speed）成本配对差 -0.0002%，同成本时间配对差 -3.0033%。实验记录「HeapKey-compacted sparse-Prim heap: sift loops compare cached int priorities instead of Heap[p]-＞Rank pointer chases; ascent output bit-identical, ascent time -10..-12%, time-to-cost -3.0% at preserved costs.」。

该岛在方向板记录了 7 项声明，最后一项为「Execution-efficiency: replace the ascent's sparse-Prim heap sift loops with cached int priorities (HeapKey) so pointer-chase cache misses are removed; bit-identical ascent output, pure speed.」。

### S2

该岛的已接受版本记录中没有本岛提交。

该岛在方向板记录了 6 项声明，最后一项为「Negative result established: 30s tours are exhaustively 2-opt/Or-opt(64)/swap/window-DP optimal, so GPU move-scoring has no headroom; closing out.」。

## 开发集累计收益与独立测试

主岛与探索岛的最后版本在绝对截止后按 Judge 账本冻结，源码指纹与账本复核。主岛最终版和原版共用同一逻辑线程上的串行 Pool，以相同的 30 秒外部墙钟、求解种子和构建配置运行。终评关闭 MPS，CUDA 候选独占 GPU。

独立测试沿用 T17 的五种分布和 4,000 节点规模，使用启动前在操作机冻结的新实例生成种子。冻结验证前，研发服务器仅收到清单摘要。测试与开发集重测各有 15 对，开发重测使用独立求解种子。

独立测试清单 SHA-256 为 `1ebe4c4f98f737aae8ac9af7c73a8a5f3236378dde1c1314a69acab5e6fba73a`。

| 集合 | 有效配对 | 最终成本差 | 胜／平／负 | 最终版达到配对原版成本 | 两者均达标时的时间差中位数 | 原版／最终版失败 |
|---|---:|---:|---:|---:|---:|---:|
| 开发集重测 | 15/15 | +0.0000% | 0/15/0 | 15/15 | -5.8653% | 0/0 |
| 独立测试 | 15/15 | -0.0003% | 4/11/0 | 15/15 | -5.2683% | 0/0 |

成本差按实例内的配对种子差取均值，再对实例等权平均。耗时比较以每个种子的原版最终成本为目标。负值表示最终版的成本更低或达标更早。

| 独立实例 | 有效配对 | 最终成本差 | 最终版达标 | 达标时间差中位数 |
|---|---:|---:|---:|---:|
| test-clusters-4000 | 3/3 | -0.0001% | 3/3 | -4.2497% |
| test-density-4000 | 3/3 | -0.0008% | 3/3 | -8.7924% |
| test-grid-4000 | 3/3 | -0.0002% | 3/3 | +1.6928% |
| test-strip-4000 | 3/3 | +0.0000% | 3/3 | -10.3323% |
| test-uniform-4000 | 3/3 | -0.0003% | 3/3 | -7.9369% |

## GPU 优化效果

- G 的归档记录包含 7 棵执行过 CUDA 求解的候选树。这些树提交了 1 次完整评估，其中 0 次通过。
- S1 的归档记录包含 0 棵执行过 CUDA 求解的候选树。这些树提交了 0 次完整评估，其中 0 次通过。
- S2 的归档记录包含 3 棵执行过 CUDA 求解的候选树。这些树提交了 2 次完整评估，其中 0 次通过。

冻结主岛版本的终评全部使用 CPU，配对数据衡量最终 CPU 路径的表现。

研发资源采样 4305 组，共享 GPU 利用率采样峰值 100%，Pool CUDA 作业采样峰值 2。

## 复现材料

- [冻结版本、方向和逐轮评估账本](t18/research.json)
- [独立测试实例指纹与求解设置](t18/holdout-manifest.json)
- [逐次终评数据和收敛时间戳](t18/results.jsonl)
- [配对汇总](t18/paired-summary.json)
- [最终源码补丁](t18/solver.patch)，在原版求解器源码根目录用 `git apply -p3` 应用。
