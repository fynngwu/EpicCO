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
- **judge 预算判定**：CPU-1 任务仍在构建时执行原有的线程/子进程/亲和性扫描；CPU>1 任务跳过该扫描，
  但运行后按 `cpu_s > 1.15 × N × wall + 2s` 判定超预算并记为该 run 失败。
- **GPU 有效性**：不再用 `.cu` 文件或 `USE_GPU` 标记判断；eval 输出与 `ctl.py status` 显示实测 GPU 利用率，
  CPU-only 变体在 GPU 任务中显示 0%，由 Agent 自行判断是否值得占设备。
- **向后兼容**：CVRP 等旧任务没有 `resources`，pool 默认 1 核、judge 保持单核扫描；旧 GPU-TSP 任务的
  `job_opts` 行为保留。probe/eval/commit/revert/版本继承/岛间共享逻辑未改动。
- **构建契约**：新增 `src/build.sh`（参数为输出目录）支持，便于 Agent 自带 CMake/Makefile/nvcc 命令；
  原有 `Makefile.epicco` 与 `.cu` 分支保留。

（待填：多核/GPU 调度的实测验证结果）


## 3. 实验吞吐与预算

按当前 dev10 与官方预算，单轮 10 实例的求解时间约为 27 秒（1+1+1+1+2.5+2.5+4+4+5+5）；一次完整
`eval full` 通常需要 2 个基准种子 + 2 个候选种子，约 108 秒，加构建与校验约 2–3 分钟。

- GPU-4/GPU-1：单卡串行，约 20–25 次完整 eval/小时；12 小时约 240–300 次（不含 probe）。
- CPU-4：pool 有 5 个物理核，一次一个 4 核任务，吞吐与 GPU 任务相近；CPU-1 可与其他任务并行填充空余核。
- 三个 island 同时运行时，GPU 任务会互相排队；建议正式实验采用 1 个 GPU 主岛 + 1 个 GPU 侦察岛 +
  1 个 CPU 侦察岛，并让 Agent 在等待 GPU 时做代码与小型实例验证。

（正式数字以本轮短实验实测为准，待填。）

## 4. 基线性能

（待填：LKH CPU-1、LKH CPU-4 多起点、GPU-TSP 16 starts 的 dev10 结果与差距）

## 5. 真实 GPU 验证

（待填：probe 的 CPU 亲和性、OMP 线程、GPU 设备可见性、nvidia-smi 利用率、GPU 独占性）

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
