# EpicCO CPU–GPU 异构 TSP 研发：准备阶段报告

> 状态：准备与验证阶段，未启动新的正式长实验。
> 日期：2026-12-09。所有数字来自本机实测或服务器日志，未使用任何未验证的估计。

## 1. 研究目标与整体架构

目标：在固定 wall-clock 预算下构建尽可能强的通用 TSP 求解器，充分利用多核 CPU 与单张 GPU；
LKH-3、EAX、cuGenOpt 等只作为知识来源和对照基线，不要求保留其架构。

整体结构沿用 EpicCO 的自动算法研发闭环（Agent 提出假设 → probe → eval → commit → 岛间共享），
但把计算资源从“单核”扩展为任务级可配置：

| 模式 | 物理 CPU 核 | GPU | 用途 |
|---|---:|---:|---|
| CPU-1 | 1 | 0 | 原版严格约束，向后兼容 |
| CPU-4 | 4 | 0 | 多核 CPU 搜索基线/新算法 |
| GPU-1 | 1 | 1 | GPU 中心设计 |
| GPU-4 | 4 | 1 | 主力异构配置 |

三个 island 共享冻结 dev10、同一评价协议和独立验证器；正式长实验尚未启动。

数据集安排：

- `data/tsp/dev10`：研发集，n=100/200/500/800/1000 各 2 个（均匀+聚类），哈希冻结，所有 island 相同；
- `data/tsp/test10`：独立测试集，新种子，优化期间不可见；
- `data/tsp/large6`：大规模泛化集，n=2000/5000/10000 各 2 个，新种子，仅收尾使用；
- `data/fetch_tsplib.sh`：按固定名单下载 TSPLIB95 实例到评测机，第三方实例不进入仓库。

评价指标：固定预算解质量、time-to-target、最优命中率、跨规模、跨种子稳定性、独立集泛化、
CPU/GPU/显存/端到端成本；所有 tour 由 `framework/problems/tsp.py` 独立重算。


## 2. 资源调度实现

改动集中在 `framework/pool.py`、`framework/judge.py`、`framework/problems/tsp.py` 和监控脚本：

- **任务声明**：`camp.json` 新增 `resources: {"cpus": N, "gpu": 0|1}`。没有该键的旧任务保持 CPU-1 严格规则。
- **pool 多核分配**：队列任务新增 `cpus` 字段；pool 从“每物理核一个槽”的空闲表中一次性取 N 个物理核，
  用 `sched_setaffinity` 把进程钉在这 N 个核上，并注入 `TSP_THREADS/OMP_NUM_THREADS/MKL_NUM_THREADS/
  OPENBLAS_NUM_THREADS=N`。核数不足时任务排队，不会与其它任务共享核心。
- **GPU 独占**：沿用“设备槽”机制，`SE_GPU_SHARE=1` 时一个设备同一时刻只属于一个任务；任务得到
  `CUDA_VISIBLE_DEVICES`。pool 在任务运行期间每 2 秒用 `nvidia-smi` 采样该设备的利用率和显存，
  把 `gpu_util_max/gpu_util_mean/gpu_mem_max` 写入 done 记录。
- **judge 预算判定**：CPU-1 任务仍在构建时执行原有的线程/子进程/亲和性扫描，运行后保留原有的
  `cpu_s > 1.03 × wall + 2s` 单核判定；声明 N>1 核的任务跳过构建扫描，运行后按
  `cpu_s > 1.15 × N × wall + 2s` 判定超预算并记为该 run 失败。
- **GPU 有效性**：不再用 `.cu` 文件或 `USE_GPU` 标记判断；eval 输出与 `ctl.py status` 显示实测 GPU 利用率，
  CPU-only 变体在 GPU 任务中显示 0%，由 Agent 自行判断是否值得占设备。
- **向后兼容**：CVRP 等旧任务没有 `resources`，pool 默认 1 核、judge 保持单核扫描；旧 GPU-TSP 任务的
  `job_opts` 行为保留。probe/eval/commit/revert/版本继承/岛间共享逻辑未改动。
- **构建契约**：新增 `src/build.sh`（参数为输出目录）支持，便于 Agent 自带 CMake/Makefile/nvcc 命令；
  原有 `Makefile.epicco` 与 `.cu` 分支保留。

实测（2026-12-09，RTX 4060 Laptop）：`tests/validate_hetero_resources.py` 的 19 项检查全部 PASS：
4 核任务亲和性为 [0,1,2,3]、`OMP/TSP_THREADS=4`；1 核任务只得到 [4]；4 核任务与 GPU 任务在时间上重叠
且核心不相交；两个 GPU 任务不重叠；GPU 任务看到 device 0；GPU 利用率实测 max 100%、mean 66.7%；
超时任务在 1.00 s 被杀死并标记 `timed_out`；失败任务记录 `rc=7`；pool 在失败后继续正常服务；
**GPU-4 任务（4 核 + GPU）**亲和性为 4 个不同物理核、看到 device 0、利用率 max/mean 100%，并与
1 核任务并发且核心不相交。详见第 5 节。


## 3. 实验吞吐与预算

按 dev10 与官方预算，单轮 10 实例的纯求解时间约为 27 秒（1+1+1+1+2.5+2.5+4+4+5+5）；一次完整
`eval full` 通常需要 2 个基准种子 + 2 个候选种子，约 108 秒，加构建与校验约 2–3 分钟。

实测（2026-12-09）：

- **标定**：S6（LKH CPU-4）3 个种子 wall 80 s；S5（GPU-1，CUDA 种子）84 s；G4（GPU-4，CUDA 种子）
  168 s。G4 与 S5 的 GPU 标定串行，G4 等待 S5，说明单卡确实被独占调度，没有并发抢占。
- **基线**：CPU-4 的 4 起点跑完 dev10 用 27.4 s；GPU-1 的 16 starts 用 27.6 s（见第 4 节）。
- **三岛并发**：pool 固定 5 个物理核；GPU 任务串行，CPU-4 任务使用 4 个空核，1 核任务填充剩余核。
- **10 分钟三岛 smoke（10:27:35–10:37:35）**：三岛标定完成，三岛 drive 会话启动；用同一 v0 树手动
  probe 验证三条完整闭环（claim → build → run → verify → ledger）：
  - **S6 CPU-4**：`eval_001`，2 实例 × 2 种子 = 4 runs，0 失败，`cpus=4`，CPU 时间约 0.9 s / 1 s wall；
  - **S5 GPU-1**：`eval_001`，4 runs，0 失败，`cpus=1`，device 0，GPU 利用率 max 96% / 66% / 2%；
  - **G4 GPU-4**：`eval_001`，4 runs，0 失败，`cpus=4`，device 0，GPU 利用率 max 95% / 93% / 32%。
  - G4 的 Agent 在 10 分钟内完成了 CUDA 种子的构建，但尚未自行发起 eval；probe 由收尾验证发起，
    覆盖了 GPU-4 的完整闭环。
- **5 分钟确认 smoke（更新 watchdog/judge 后）**：启动阶段不再出现 watchdog 误报，标定缓存命中，
  三岛会话启动，10:43:59 干净停止（`launch rc=1` 是 deadline 的正常退出），0 个残留进程。
- probe 只是闭环/隔离验证，不是算法结论；CUDA 种子在相同树上的两次 probe 就有约 0.43% 的测量差异，
  说明其方差明显高于 LKH，正式评价必须固定种子并记录有效/无效 tour。

## 4. 基线性能

在冻结 dev10、官方预算下实测（2026-12-09，`framework/hetero_baseline.py`）：

| 求解器 | 资源 | dev10 平均差距 vs CPU-1 LKH | 逐规模差距（%） | wall |
|---|---|---:|---|---:|
| 原始 LKH，单起点 | CPU-1 | 0（冻结 bks 即其参考值） | 全部 0 | — |
| LKH 4 个独立起点，取最好 | CPU-4 | **+0.0003%** | n=100 0；n=200 0；n=500 0；n=800 +0.0035；n=1000 -0.0022 | 27.4 s |
| CUDA ILS，16 starts | GPU-1 | **+2.4818%** | n=100 +1.179；n=200 +1.347；n=500 +2.707；n=800 +3.385；n=1000 +3.791 | 27.6 s |

解读：

- dev10 已经被单核 LKH 饱和，**4 核 4 起点并不能在成本上超过单核参考**（+0.0003% 是噪声量级，
  只在 c800 上略差 1 个单位、u1000 上略好 1 个单位）。多核的资源收益必须到更难/更大的实例上才看得出来；
  这正是下一轮要用 large6、TSPLIB 和困难合成集的原因。
- 既有 CUDA ILS 种子的质量在固定预算下明显落后（平均 +2.48%，n=1000 +3.79%）；它可以作为 GPU 侧的
  正确性/速度参照，但不能直接作为最终算法。本轮 10 个 GPU tour 都通过了独立验证器，但高 start 数下的
  竞态仍然存在（见第 6 节），所以基线使用保守的 `starts=16`，无效 tour 会被计数而不是隐藏。
- 两条基线的 wall 都约 27.5 s，说明在当前 dev10 预算下，“跑完 10 个实例”的时间主要由预算决定，
  而不是由 CPU/GPU 吞吐决定；吞吐差异要到更多 eval 或更大实例上才显现。

## 5. 真实 GPU 验证

2026-12-09 在服务器 `~/epicco-hetero` 上用真实 RTX 4060 Laptop 运行
`python3 tests/validate_hetero_resources.py`，19 项检查全部 PASS：

| 检查 | 实测 |
|---|---|
| 4 核任务的亲和性 | `affinity_cpus=4`，核心 [0,1,2,3] |
| 4 核任务的 OpenMP 线程 | `omp_threads=4`（pool 注入 `OMP_NUM_THREADS/TSP_THREADS=4`） |
| 1 核任务的亲和性 | 只得到 [4] |
| 4 核任务与 GPU 任务并发 | 时间重叠，核心集合不相交（[0,1,2,3] vs [4]） |
| 两个 GPU 任务 | 不重叠，第二个等第一个结束后才开始 |
| GPU 设备可见性 | `device=0`，`NVIDIA GeForce RTX 4060 Laptop GPU` |
| GPU 利用率采样 | `gpu_util_max=100%`，`gpu_util_mean=66.7%`（任务运行期间每 2 s 采样） |
| 超时任务 | 1 s 限制，1.00 s 被杀死，`timed_out=true` |
| 失败任务 | `rc=7` 被记录，pool 未退出 |
| 失败后的恢复 | 后续 1 核任务正常运行，亲和性/线程数正确 |
| **GPU-4 任务的亲和性** | `affinity_cpus=4`，4 个不同物理核 [0,2,3,1] |
| **GPU-4 任务的设备与利用率** | `device=0`，`gpu_util_max/mean=100%` |
| **GPU-4 与 1 核任务并发** | 时间重叠，核心不相交（[0,2,3,1] vs [4]） |

结论：多核亲和性、GPU 独占、GPU-4（4 核 + GPU）并发、GPU 利用率实测、超时和异常恢复都在真实硬件上
验证通过。GPU 利用率是 `nvidia-smi` 的实测值，不是从 `.cu` 文件或 `USE_GPU` 标记推断的；CPU-only
变体在 GPU 任务中会显示 0%，Agent 需要自己判断是否值得占用设备。

验证过程中发现并修复了两个问题：

- probe 的 GPU burn 循环原来按固定 launch 次数运行，实际只忙约 0.4 s，2 s 采样可能完全错过；改为按
  wall-clock 截止时间循环后，GPU 利用率稳定被采样到（max 100%）。
- watchdog 在启动时把“心跳/ledger 尚不存在”误判为长时间停顿并写 `RESTART`；现在缺失的心跳/ledger 被
  跳过，只有已存在且超过阈值才告警。10 分钟 smoke 的启动阶段不再出现误报。

## 6. 尚未解决的问题与风险

- **GPU-TSP 种子的并发竞态**：既有 CUDA ILS 在高 start 数下会偶发非法 tour（同一种子可能一次有效、
  一次无效）；定位到 `upstream/tsp_gpu/src/solver_gpu.cu` 的 `update_best`：多个线程在同一个 block 内
  比较并写入 `bestcost[bid]`/`besttour`，缺少单写者或原子保护，可能交错写入半条 tour。本轮用
  `starts=16` 的保守配置做基线，正式研发前必须修复（例如 block 内归约后仅由 0 号线程写）或重写该种子。
- **单卡吞吐**：RTX 4060 Laptop 是唯一 GPU，多个 GPU island 会串行；需要把 GPU 任务与 CPU-only
  任务错峰，否则 Agent 会把时间花在排队上。
- **短预算开销**：n=100/200 的预算只有 1 秒，kernel 启动、显存分配与传输可能吞掉全部收益；
  GPU 方案应优先在 n≥500 上证明价值。
- **8GB 显存**：限制种群规模、候选边表与批量 move 的占用；需要显式预算与回退路径。
- **可复现性**：GPU 上的 atomic 顺序、并发 move 选择会破坏确定性；评价必须固定种子并记录
  有效/无效 tour，不能只信求解器自报。
- **过拟合 dev10**：十个实例不足以证明泛化；任何改动都要在 test10、large6 与 TSPLIB 上复核。
- **compute-sanitizer 缺失**：本轮 apt 镜像下载卡住，未能安装 CUDA sanitizer；竞态目前由黑盒
  测试（多种子/多 start 的非法 tour）确认，正式研发前应补装或在代码层消除共享写冲突。


## 7. 建议的下一轮研发方案

- **hetero_G4（GPU-4，主岛）**：从修复后的 CUDA 种子或最佳 LKH 起点出发，优先验证“批量 2-opt/3-opt
  候选评估 + 冲突消解 + 统一 apply”的 GPU 局部搜索；以 n≥500 的实例为主要收益来源。
- **hetero_S5（GPU-1，侦察岛）**：探索 GPU 中心的轻量结构（多起点、种群、GPU 构造候选集），
  在 1 核 CPU 预算下验证 GPU 是否能独立支撑搜索。
- **hetero_S6（CPU-4，侦察岛）**：从当前 12h 最佳 LKH 出发，探索多核并行 LKH/EAX、候选集并行构建与
  多起点 tour 合并，为 GPU 岛提供 CPU 侧组件与对照。
- **首批假设**：H1 GPU 批量 move 评估在 n≥500 的固定预算下提升有效 move 数；H2 CPU 候选集 + GPU 评分；
  H3 GPU 上的 EAX/AB-cycle 批量重组；H4 4 核多起点相对单核的资源收益基线。
- **评价预算**：正式 12h，每岛约 70–100 次完整 eval；先用 probe 淘汰大部分想法，完整 eval 只用于
  接近门禁的候选。
- **决策门槛**：正确性（独立验证器 0 失败）→ 固定预算下 dev 集 t 检验显著 → 独立 test10 上可复现
  → 再考虑 TSPLIB/大规模集。
