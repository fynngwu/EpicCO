# EpicCO-GPU-TSP：第一阶段报告

日期：2026-12-08　｜　状态：环境已核查，种子求解器与 EpicCO 接口已完成并在 CPU 上端到端验证；**GPU 执行与性能验证被容器阻塞**。

---

## 1. 结论摘要

已完成：

- 建立了独立的开发集（24 个训练实例、24 个留出实例、8 个微小实例），覆盖均匀、聚类、网格、混合分布，生成种子全部记录；未使用任何 TSPLIB 正式实例或参考路径。
- 实现了 `framework/problems/tsp.py`：TSPLIB EUC_2D 解析、独立路径验证器、实例校验、构建/运行/进度接口、GPU 资源申请钩子。
- 实现了 GPU 种子求解器 `upstream/tsp_gpu/`：候选表 + 最近邻初始解 + GPU 多起点 2-opt/Or-opt 局部搜索 + 双桥扰动 ILS；同一份代码可用 `nvcc` 构建 GPU 版，也可用 `g++ -DCPU_ONLY` 构建 CPU 参考版。
- CUDA 源码已用 **nvcc 12.4（sm_70）实际编译通过**；CPU 参考版在 8 个 n≤15 的实例上**全部达到 Held-Karp 精确最优**。
- 用单线程 CUDA 模拟器（`tests/emu_test.cpp`，`blockDim=1`，直接编译并运行 `solver_gpu.cu` 中的同一份 device 函数）验证了 GPU 代码的算子/索引/移动应用逻辑：8 个 n≤15 实例全部精确最优，n=50/100 输出有效且合理。它**不验证并行竞争和性能**，但排除了“CUDA 代码把 tour 弄坏/算错移动”这一类错误。
- 修改了 `framework/pool.py` 与 `framework/judge.py`：评价池现在按 GPU 设备调度，一个评价任务独占一张 GPU（`CUDA_VISIBLE_DEVICES`），没有 GPU 时明确失败而不是静默用 CPU；CPU 问题完全不受影响。
- 新增三岛任务文件、GPU 专用提示词、`launch_tsp_islands.sh` / `stop_tsp.sh` / `status_tsp.sh`、GPU/进度监控。
- 用 CPU 参考后端跑通了完整流程：24 实例校准（72 次运行，0 失败）→ 声明方向 → 修改源码 → 构建 → probe → `eval full` → 提交门 PASS → 版本 v1（用新种子重测）。这验证的是**评价与选择管线**，不是 GPU 性能。

未完成（阻塞或待验证）：

- **没有在真实 GPU 上运行过任何 kernel**：本机只有 Intel 核显，无 `nvidia-smi`/`nvcc`；学校 GPU 需要先在 SothisAI 门户申请容器，旧容器 SSH 端口 50019 已关闭。
- 单线程模拟不覆盖并行执行：`__syncthreads` 的块级一致性、共享内存归约的竞争、并发反转/旋转、CUDA 占用率与性能都必须在真实 GPU 上验证。
- 没有 GPU 上的解质量、运行时间、利用率、显存数据。
- 没有运行 cuOpt、GPU 版 LKH、EAX 的对照实验；目前只有本机编译的 LKH-3 CPU 基线。
- 没有跑真实的 LLM Agent 会话（本会话的权限分类器拒绝以 skip-permissions 启动 Claude 子进程）；管线本身已用 `ctl.py` 手工驱动验证。

---

## 2. 环境事实（已核查）

| 项目 | 结果 |
|---|---|
| 本机 OS | Ubuntu 24.04.4 LTS |
| 本机 CPU | i7-13700HX，24 硬件线程（16 物理核） |
| 本机内存 | 15 GiB（当时约 12 GiB 已用） |
| 本机 GPU | 仅 Intel Raptor Lake UHD 核显；`/dev/nvidia*` 不存在 |
| 本机 CUDA | 无 `nvidia-smi`、无 `nvcc`（为编译检查临时用 conda 装了 CUDA 12.4 工具链，仅编译器，无设备） |
| 学校入口 | `10.20.63.11:6080` 是 SothisAI 登录门户（HTTP 200，跳转 `/login/index.jsp`） |
| 旧容器 | SSH 端口 `50019` 拒绝连接；配置文件 `~/.ssh/config` 已过期 |
| 登录节点 | `admin01` 的 22 端口可达，但按要求**未在登录节点上做任何探查或计算** |

**需要你完成的一步**：在 SothisAI 门户申请/启动一个 GPU 容器，并把容器的 SSH 端口（或容器内直接打开的终端）给我。容器需要：

- 1 张 NVIDIA GPU（T4/V100/A100/A800 均可；第一阶段单卡），显存 ≥ 8 GB；
- 驱动与 CUDA Toolkit（含 `nvcc`，建议 12.x），`nvidia-smi` 可用；
- ≥ 8 个 CPU 核、≥ 16 GB 内存（三岛 Agent 会话 + 评价池）；
- `proot`、`claude` CLI、以及当前 DeepSeek Flash 的 `~/.claude/settings.json` 配置；
- 能访问项目目录（或允许我把代码打包上传）。

容器分配后，以下字段需要记录进报告（`tests/run_gpu_checks.sh` 会打印前两项）：

| 字段 | 命令 | 当前状态 |
|---|---|---|
| GPU 型号/数量/显存 | `nvidia-smi --query-gpu=index,name,memory.total --format=csv` | 待容器 |
| 驱动版本 | `nvidia-smi --query-gpu=driver_version --format=csv,noheader` | 待容器 |
| CUDA / nvcc | `nvcc --version` | 待容器（本机仅有 12.4 编译器用于编译检查） |
| compute capability | `nvidia-smi --query-gpu=compute_cap --format=csv,noheader` | 待容器 |
| CPU / 内存 | `nproc`、`free -g` | 待容器 |
| 磁盘/配额 | `df -h ~` | 待容器 |
| 容器限制 | 平台页面 / `nvidia-smi` 可见设备数 | 待容器 |
| GPU 访问权限 | 在容器内运行 `nvidia-smi` 与一次 `nvcc` 编译 | 待容器 |

---

## 3. 收集到的成熟算法与真实代码

详见 [gpu-tsp-algorithms.md](gpu-tsp-algorithms.md)。许可证结论：

| 项目 | 许可证 | 用途 |
|---|---|---|
| [cuGenOpt](https://github.com/L-yang-yang/cugenopt) | MIT | 通用 GPU 元启发式：种群、算子序列、AOS、关系矩阵、多 GPU；TSP 实现较轻量 |
| [Multi-GPU k-opt TSP](https://github.com/wenbaoQIAO/Multiple_GPUs_Parallel_4opt_5opt_6opt_Massive_variable_23456-opt_moves_for_TravelingSalesmanProblem) | **CC BY-NC 4.0** | 完整 2–6-opt、多 GPU 划分、线性时间无冲突移动选择；**只做设计参考，不复制代码** |
| [tsp-eax-ga](https://github.com/UriHayun/tsp-eax-ga) | MIT | EAX 的 AB 图、AB 环、边组装交叉；交互式程序，交叉算子可参考 |
| [LKH-3](https://github.com/c4v4/LKH3)（镜像） | 官方 LKH 为研究用途许可，仓库根目录无 LICENSE | CPU 基线；已在本机编译 |
| [NVIDIA cuOpt](https://github.com/NVIDIA/cuopt) | Apache 2.0 | GPU 路由/TSP 基线；Python API，依赖 cuDF，需在容器中装 |
| [Booth](https://github.com/Zaneham/Booth) | Apache 2.0 | CUDA→x86/AMD/NVIDIA 编译器；已编译；仅支持 kernel 调用约定，不能替代完整 CUDA runtime |
| [AdaptiveCpp](https://github.com/AdaptiveCpp/AdaptiveCpp) | Apache 2.0（附 LLVM 例外） | 未来 SYCL 可移植层，第一阶段不用 |
| [ZLUDA](https://github.com/vosen/ZLUDA) | Apache 2.0 / MIT 双许可 | 未来 AMD 兼容层，第一阶段不用 |

未能读取：Burtscher 的 GPU TSP 页面（连接被拒）、arXiv 2608.21233 / 2612.10129（本机网络超时）。需要在容器或可访问 arXiv 的网络中补读。

---

## 4. 已实现的求解器

`upstream/tsp_gpu/`：

1. CPU 构建 k 近邻候选表（n≤4000 暴力，n>4000 网格）。
2. 一个最近邻 tour，其余起点由双桥扰动生成。
3. 一个 CUDA block 负责一条完整 tour：候选表上的 best-improvement 2-opt + Or-opt（段长 1–3），block 内共享内存归约选最佳移动，整块并行执行反转/旋转。
4. 每个 block 保存自己的最优 tour，双桥扰动后继续；host 按 wall-clock 预算反复启动 kernel，只回读每 block 的最优代价，改进时回读 tour。
5. 输出 TSPLIB `TOUR_SECTION` 与 `time;cost;best` 进度文件。

关键设计：block 之间完全独立，因此并发移动不会互相破坏 tour；这是当前版本正确性的基础，也是下一步要换掉的性能瓶颈（每 block 每次只执行一个移动）。

CPU 参考版与 LKH-3 在同一台机器、同样 5 s 预算下的结果（开发集，均匀分布；两个求解器都会在提前收敛时停止）：

| n | 本种子 CPU | LKH-3 | 差距 |
|---:|---:|---:|---:|
| 100 | 8,113 | 8,104 | +0.11% |
| 500 | 17,304 | 16,820 | +2.88% |
| 1000 | 24,086 | 23,248 | +3.60% |
| 2000 | 35,451 | 32,570 | +8.85% |

这些是 **CPU 参考实现**的数字，不是 GPU 结果；GPU 版预期在相同时间内显著更好（多起点并行），但必须实测后才能下结论。LKH 在 n=100 时 0.01 s 就结束，说明它在小实例上远未用满预算。

---

## 5. 已验证的框架集成

- **GPU 资源分配**：`pool.py` 新增 `SE_GPU_IDS` / `SE_GPU_SHARE`；带 `"gpu": 1` 的任务只有在设备空闲时才启动，并注入 `CUDA_VISIBLE_DEVICES`；GPU 任务与 CPU 任务可同时调度。已用假设备 `0` 测试：两个 GPU 任务串行（各 1.2 s），CPU 任务立即并行；`SE_GPU_IDS` 为空时 GPU 任务返回 `rc=-2` 并给出明确原因。
- **评价接口**：`judge.py` 通过插件钩子 `job_opts()` 申请 GPU；CVRP 等 CPU 问题没有该钩子，行为不变。
- **单核约束**：GPU 求解器仍只用一个 CPU 核；CUDA 源码（`.cu/.cuh`）本来就不在 `single_core_violation` 的扫描后缀内，CPU 侧没有线程/子进程。
- **端到端 CPU 验证**：24 个训练实例、3 个种子校准共 72 次运行，0 失败；随后完整走通 `claim → 改代码 → 构建 → probe → eval full → commit`，提交门 PASS，v1 用新种子重测。该测试营地已删除，避免与真实实验混淆。
- **监控**：`gpu_monitor.py` 每 5 s 记录 GPU 利用率/显存/温度/功耗、池队列、各岛版本/评估数/最近失败/参考值/Token 用量到 `logs/gpu.csv` 与 `logs/tsp_status.{json,txt}`。

---

## 6. 尚未验证 / 不能声称的内容

- 不能说“GPU 版比 LKH 好”或“GPU 加速有效”：**尚未在 GPU 上运行过一次**。
- 不能把 CPU 参考版的数字当作 GPU 性能；报告和日志中已明确标注 `backend=cpu`。
- 未测 cuOpt、GPU-LKH、EAX 的 GPU 基线；未测多卡；未测 TSPLIB 正式集。
- 未跑真实 LLM Agent 回合（权限分类器阻止；可由你在容器里直接运行 `./launch_tsp_islands.sh`，或在本会话中授权）。

---

## 7. 下一阶段最值得尝试的方向（研究假设）

按预期收益排序：

1. **批量无冲突移动**（最大收益）：当前每 block 每次只应用一个最佳移动。改为一次收集大量候选移动，做边冲突图上的极大匹配/线性筛选，再并行应用。QIAO 的代码证明了线性时间筛选的可行性；我们独立实现。
2. **LKH 风格候选剪枝 + don't-look bits**：α-nearness、5-opt/链式 Lin–Kernighan 的收益估计，GPU 负责大规模候选评估，CPU 负责链的决策；比“完整 k-opt 暴力枚举”更可持续。
3. **EAX 种群的 GPU 化**：AB 图/AB 环的构造可以按边并行；把 EAX 的边组装与 GPU 局部搜索结合，是针对“小中实例停在深局部最优”的正确工具。
4. **多轨迹信息共享**：全局精英边池/关系矩阵（cuGenOpt 的 G/O 思路）指导扰动与候选排序；注意不要退化成简单的重启。
5. **大规模实例的 GPU 图划分/粗化**：n 很大时先聚类/粗化，子问题并行求解再重组；当前种子只做到 n≈2000 的开发规模。
6. **混合种子**：GPU 多起点 2-opt/3-opt 生成优质初始解，CPU LKH 做精修；作为与纯 GPU 原生种子并列的第二条进化线。

评价纪律：固定随机种子的配对实验；端到端计时包含读入、候选表、CPU↔GPU 传输、搜索和输出；同时报告“固定时间下的质量”和“达到指定质量的时间”；把纯算法收益、GPU 加速收益、硬件资源收益分开记录。

---

## 8. 在 GPU 容器中如何开始

部署包：`dist/epicco-gpu-tsp-20261208.tar.gz`（约 403 KB，SHA-256 见 `dist/SHA256SUMS`），解压到现有 EpicCO 根目录即可覆盖/新增本阶段文件。

```bash
# 1) CUDA 与 GPU 检查
nvidia-smi
nvcc --version

# 2) 编译并做真实 GPU 验证（小实例 + 精确最优 + 进度文件 + 利用率 + 后端必须是 gpu）
./tests/run_gpu_checks.sh

# 2b) 在没有 GPU 的机器上回归 CUDA 设备代码（仅正确性，不是性能）
g++ -O2 -std=c++17 -DTSP_EMU -Iupstream/tsp_gpu/src -Itests tests/emu_test.cpp -o /tmp/emu_test -lm
/tmp/emu_test data/tsp/tiny/tsp_u10_00.tsp /tmp/e.tour 30 8

# 3) 三岛实验（共享一个 GPU 评价池；每个评价任务独占 GPU）
SE_GPU_IDS=0 ./launch_tsp_islands.sh
./status_tsp.sh
./stop_tsp.sh
```

容器内请设置 `TSP_REQUIRE_GPU=1`（启动脚本已默认设置）：此时 `-cpu` 会被求解器直接拒绝，避免把 CPU 参考结果混进 GPU 实验。若容器只有一张卡，三个岛会共享同一张卡：评价按 GPU 串行，这是有意为之，避免计时实验互相干扰。若有多张卡，设置 `SE_GPU_IDS=0,1,...`。
