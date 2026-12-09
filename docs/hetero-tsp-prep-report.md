# EpicCO CPU–GPU 异构 TSP 研发：准备阶段报告

> 状态：准备、修复与验证阶段；**未启动正式长时间研发实验**，等待审阅。
> 日期：2026-12-09。数字来自本机/服务器实测日志；未验证的数字明确标注。

## 1. 问题根因、修复与代码位置

### 1.1 统一时间预算

- **问题**：旧实现把 TSP 预算压到 `max(1, min(30, n/200))` 秒，与 CVRP 的预算规则混在一起；
  预算之外还叠加 I/O slack，导致端到端时间不可比。
- **修复**：`framework/problems/tsp.py:time_limit(n) = 0.4*n`，`io_slack()=0`；所有任务 JSON 的
  `time_text` 改为 T(n)=0.4n（40/80/200/320/400 秒）。judge 只保留 `time_tol=0.5 s` 的判定容差和
  `time_grace=3.0 s` 的进程启动/退出余量，二者都不产生额外搜索时间。
- **位置**：`framework/problems/tsp.py`、`framework/judge.py`、`framework/tasks/*.json`、
  `framework/tasks/make_hetero_tsp_tasks.py`。
- **CVRP 不受影响**：预算函数、`PROGRESS_REQUIRED` 和任务级资源模式都只在 TSP 侧定义或声明；judge 的
  严格预算/超时/退出码判定只对 TSP 生效，CVRP 保留原有 slack、timeout 与退出码语义；CVRP 的数据、
  配置与求解器未改动。

### 1.2 judge 计时与正确性

- **问题**：旧 `run_items` 使用 `T + 5 + 0.03T + slack` 的宽松超时，不检查退出码，不复用独立验证，
  且上一次运行的 solution 文件可能被本次失败运行误用。
- **修复**：每次运行前删除旧 `.sol` 与 `.PG.csv`；单调时钟记录 `elapsed`；超时 `T+3 s`；
  要求 `rc==0`、未超时、`elapsed<=T+0.5`、tour 通过独立验证；CPU 时间按声明的核数判定
  （1 核 `1.03*wall+2`，N 核 `1.15*N*wall+2`，GPU 任务 `1.25*wall+2`）；失败 run 记录
  `rc/timed_out/msg` 并排除出质量统计。
- **位置**：`framework/judge.py:run_items`、`framework/executor.py:assess`。

### 1.3 anytime 进度

- **问题**：旧 LKH 适配器只在结束时写一个进度点，无法做 time-to-target；进度文件也没有被校验。
- **修复**：`setup.sh` 在 LKH 的 `LKHmain.c` 每次 `WriteTour(TourFileName,...)` 后插入
  `EpiccoProgress()` 钩子（不引入线程，保持 judge 的单核/单进程约束）；钩子重新读取 `TOUR_FILE`、
  检查 1..n 排列、**自行重算 EUC_2D 代价**（不信任 LKH 的 Length 行），追加 `elapsed;cost;best`；
  结束时再追加最后一点（`"a"`，不再截断）。judge 校验进度：文件存在、时间单调、代价 best-so-far、
  最后一点等于独立验证代价；`PROGRESS_REQUIRED=True`。
- 期间发现并修复一个集成错误：最初的 pthread 轮询实现会被 judge 的单核构建扫描拒绝（所有 CPU-1 LKH
  树构建失败）；改为上述钩子后，本地 CPU-1 camp 的构建、标定、eval、commit 拒绝全部通过。
- **位置**：`upstream/lkh3/adapter/epicco_cli.c`、`framework/executor.py:progress_check`、
  `framework/judge.py`。
- **另一处真实 bug**：LKH 的 `TIME_LIMIT` 用 `getrusage()` 的 **CPU 时间**，而框架预算是 wall clock；
  在多进程/后台负载下会超时。`upstream/lkh3/setup.sh` 在生成源码后把 `GetTime.c` 改为
  `CLOCK_MONOTONIC`，并在已存在的 `src/` 上可重复执行。
- **硬截止（实测发现）**：LKH 只在 trial 之间检查 `TIME_LIMIT`，n=1000 时一次 trial 可越过截止
  2.3 s（实测 402.33 s / 400 s；n=500 约 1.7 s）。旧适配器只留 0.15 s 余量，导致 4 核多起点基线
  出现 4/8、3/8 无效 run。适配器现在：
  - 在 `LKHmain` 的每个 trial 结束时写出当前最优 tour（`setup.sh` 的补丁），使 tour 文件始终对应当前
    最优；
  - 从 **T+0.35 s** 起用重复 `SIGALRM`（每 0.1 s）检查快照；有快照就把“最后一个完整 `WriteTour` 的
    最优 tour”写回解文件并 `_exit(0)`；到 T+2 s 仍无 tour 则显式失败；
  - 快照在每次 `WriteTour` 后原子更新（tmp+rename），信号处理只调用 `open/read/write/close/_exit`，
    不会读到半写的 tour。
  这样越界 trial 不会带来额外搜索；剩余问题是 s500 的 trial 约 1.4 s，仍有 2/4 的复测 run 落在
  T+0.5 之外（见第 9 节）。同时修复 `params[nparams++] = extra[nparams]` 的未定序 bug，并删除遗留的
  pthread 轮询代码。位置：`upstream/lkh3/adapter/epicco_cli.c`、`upstream/lkh3/setup.sh`。

### 1.4 GPU 求解器正确性

- **问题**：`starts>=128` 时出现非法 tour。旧解释归因于 `update_best` 竞争。
- **根因**：`update_best` 已经是 `tid==0` 单写者并同步；真正的破坏在 **并行原地反转**
  `rev()`/`rot_left()`：多个线程在同一个 tour 上原地交换，读到半更新的 `pos/tour`。
- **修复**：改为共享缓冲区并行反转（`__shared__ int revbuf[1024]`，先并行拷贝、同步、再并行写回并更新
  `pos`；>1024 退化为单线程）；同时把距离改为 double 与验证器一致、用 `globaltimer` 设置设备端绝对
  deadline、host 每 0.5 s 一个 kernel 轮次并写进度、增加 CUDA 错误检查与 `TSP_GPU_TRACE` 诊断。
- **验证**：10 实例 × 3 seed × starts 16/64/128/256，120/120 合法；5 规模 × 2 seed × 4 档 starts，
  40/40 合法；服务器重建后 starts 16/64/128/256 在 n=1000 上均合法。
- **位置**：`upstream/tsp_gpu/src/solver_gpu.cu`、`solver.cpp`、`tsp.h`。

### 1.5 门禁

- **问题**：TSP 任务缺少 paired seeds / decrease2 / max_seeds；band 门禁需要 12 个实例而 dev 集只有 10 个；
  门禁只看最终质量，无法识别真实加速；失败即丢弃全部候选。
- **修复**：
  - `base_seeds=[1,2,3,4]`、`cand_seeds=[101,102]`、`paired=true`、`rule=decrease2`、`rounds=2`、
    `t_second=0.6`、`max_seeds=4`；
  - 新增**精确规模**配对检验（每规模 ≥4 个 instance-seed 对，t_band=2.0，t_harm=1.5）；
  - 新增**速度**门禁：两侧都必须是有效流式进度；达到 committed 最终代价的平均领先 ≥2% T、
    t_speed≥1.7、命中率 ≥80%，且质量不差于 2%（t≤1.0）；
  - 接近但未通过的候选复制到 `priv/promising/`，不因一次失败丢失；
  - 单元测试 `tests/test_gate.py` 18 项全部通过（质量通过/退化拒绝/无效 run/速度通过/速度质量退化/
    领先不足/零方差/单规模/胜+负/相同树/非流式/进度非法等）。
- **位置**：`framework/judge.py:gate4/size_pass/speed_pass/retain_promising`、
  `framework/tasks/make_hetero_tsp_tasks.py`、`tests/test_gate.py`。

### 1.6 统一执行器

- **问题**：judge、`finalize_lkh.py`、`hetero_baseline.py`、标定各自实现运行/超时/验证，规则可能不一致。
- **修复**：新增 `framework/executor.py`，唯一实现：命令构造、CPU 亲和、`OMP/TSP_THREADS`、
  `CUDA_VISIBLE_DEVICES`、`/usr/bin/time` 的 CPU 时间/峰值内存、超时、退出码、独立验证、进度校验、
  构建（带源码检查钩子）。judge 的 `run_items`、`finalize_lkh`（`finalize_hetero` 只是路径包装）、`calibrate.py`、
  `baseline_multistart.py`、`final_compare.py`、`hetero_baseline.py` 全部调用它；运行、超时、验证、
  进度的语义只有一份实现。
- **位置**：`framework/executor.py` 及各调用方。
- **最终测试不依赖岛内 v0**：`framework/final_compare.py` 在同一预算与验证器下独立运行原始 LKH-1、
  4 起点 LKH、GA-EAX-restart、固定 CUDA ILS（GPU/CPU 两种）、上一轮候选和最优岛，输出同规模等权 gap、
  胜负平、time-to-target，并可用 `--confirm` 对关键领先做重跑验证、用 `--ablate` 跑“关 GPU / 单核”
  消融。`finalize_hetero.py` 只复用
  `finalize_lkh.py` 的一套逻辑，不再有第二份运行/超时/验证实现。

### 1.7 数据集

- **修复**：新 dev10 五个规模各 2 个（均匀 + 结构化：multiscale/aniso/multiblob），旧 dev10 保留为
  `regress10`；新 test10 同规模新种子；`large6` 保留但**不进入正式结论**；TSPLIB 只取 100–1000 且
  只接受已实现的距离类型。
- **位置**：`data/make_tsp.py`、`make_tsp_dev10.py`、`make_tsp_test10.py`、`data/tsp/*`。
- 另修复 TSPLIB 解析器 bug：`EDGE_WEIGHT_SECTION` 多行时旧代码只读取第一行（EXPLICIT 全矩阵会
  得到错误的 n×n 矩阵）。现在累积到 `-1`/`EOF`；仍只接受 `EUC_2D`/`CEIL_2D` 和全矩阵 `EXPLICIT`，
  其他 `EDGE_WEIGHT_TYPE` 显式报错并排除。位置：`framework/problems/tsp.py:parse`。

### 1.8 资源调度

- **修复**：`cluster/cpus.py cores 3` 让三个 agent 会话各占一个**完整物理核**（两个线程都保留），
  pool 只使用其余 5 个物理核；最初尝试的 SMT sibling 方案会让 agent 与计时 run 争抢同一物理核
  （实测约 8% CPU 时间损失），已改为整核保留。agent 进程 `nice(19)`；pool 记录 `wait_s`、`start`、
  `elapsed`、`cpu_s`、GPU 利用率/显存；judge 记录构建时间。
- **位置**：`cluster/cpus.py`、`launch_hetero_islands.sh`、`framework/pool.py`、`framework/drive.py`、
  `framework/judge.py`。

## 2. 新统一预算与实际成本

| n | 100 | 200 | 500 | 800 | 1000 |
|---|---:|---:|---:|---:|---:|
| T(n)=0.4n | 40 s | 80 s | 200 s | 320 s | 400 s |

- 端到端：读入、初始化、候选集构建、CPU–GPU 传输、搜索、输出全部计入。
- 单 seed 跑完 dev10：ΣT = 2080 s ≈ 34.7 min。
- 标定（base_seeds 4）：4×2080 s = 8320 s ≈ 2.31 h（每岛；多核/GPU 任务串行）。
- 一次 `eval full`（候选 2 seeds，committed 基线已缓存）：4160 s ≈ 1.16 h；若进入新 seed block，
  基线再测一次，约 2.3 h。
- probe（2 seeds、最多 8 个实例）：0.7–1.1 h，取决于所选实例的规模。

实测（2026-12-09，服务器，`framework/calibrate.py`，4 seeds × 10 实例 = 40 runs）：
40/40 合法；每实例 4 个 seed 全部在预算内完成（n=1000 的 400 s 运行实测 399.9 s）；
LKH 单 seed 跑完 dev10 约 34.7 min，与 ΣT 一致。
在 4 核多起点基线（seeds 100–103）上，旧适配器因 LKH 只在 trial 间检查时限而出现 4/8、3/8 超时
（402.33 s / 400 s）；已用 T 时刻硬截止 + 最优 tour 快照修复（见 1.3），修复后重跑。
GPU 基线（2 seeds × 10 实例）：20/20 合法，所有 run 的 elapsed 在 T+0.05 s 以内（如 400.05 s / 400 s）。

## 3. 开发集设计与基线饱和

dev10 的结构化家族按规模轮换：n=100/800 多尺度层次簇、n=200/1000 各向异性簇、n=500 分离团块；
生成参数固定，不由 LKH/GPU 表现挑选。test10 同家族、新种子。

**关键实测**：在 T=0.4n 下，LKH 4 个 seed 在全部 10 个实例上得到**完全相同**的最终代价
（u100=7738、s100=2558、u200=10606、s200=4258、u500=16721、s500=3690、u800=20590、s800=7757、
u1000=22922、s1000=12324；40/40 合法，seed 间 spread=0.000%）。
不同 seed 的 tour 哈希不同，说明不是 seed 未生效，而是 LKH 已收敛到同一代价（很可能最优或极强吸引子）。

交叉验证：GA-EAX-restart（20/20 合法，2 seeds × 10 实例）在**全部 10 个实例**上与 LKH 的最终代价
完全相同（s1000=12324、s100=2558、s200=4258、s500=3690、s800=7757、u1000=22922、u100=7738、
u200=10606、u500=16721、u800=20590），两个独立成熟求解器一致，说明这些代价很可能就是最优值。

含义：
- 质量门禁在这些实例上没有信号（配对差为 0，t=0）；**可测的改进轴是 time-to-target**（同质量更早达到），
  这与研究目标的第 2 条一致；若代价确为最优，任何算法都不可能在该预算下“更低”。
- 若要求“同预算下更低代价”，在 n≤1000、0.4n 预算下几乎必然要求 LKH 未达最优；需要用更难的实例结构，
  但不能靠挑选反 LKH 实例。已用 ties/rings/grid 三类候选结构做 400 s 试点（见第 5 节），
  以判断是否存在真实的代价空间。

试点（T=400 s，n=1000，2 seeds，服务器实测）：
- 完美网格（无抖动，n=1000）：两 seed 均为 30114，spread=0；
- 同心环（rings）：两 seed 均为 8673；粗网格/大量等距边（ties）：两 seed 均为 3408。
三个候选结构全部饱和（spread=0），说明在 n≤1000、400 s 下换结构并不能可靠制造质量空间。
结论：**在 0.4n 预算下，n≤1000 的质量轴基本饱和**；可测的主轴是 time-to-target 与跨规模/结构泛化。
若必须追求“同预算更低代价”，需要更大的 n（已排除）或经过公平验证的更难实例族，建议单独审阅。

## 4. 门禁逻辑与验证

见 1.5。接受路径：
1. 整体质量：配对均值改进 ≥1.7 SE；
2. 单一精确规模：≥2.0 SE 且无规模变差 ≥1.5 SE；
3. 速度：两侧流式、领先 ≥2% T、t≥1.7、命中率 ≥80%、质量不差于 2%。

`decrease2` 允许第二轮新种子；`max_seeds=4`；任何路径都要求无失败 run 且不差于原始求解器。
阈值未下调。合成结果单元测试 18/18 通过。

门禁的 `t≥1.7` 是**研究接受**阈值（决定是否进入下一轮演化），不等同于论文显著性；论文结论以最终
测试的独立种子配对结果和置信区间为准，二者在报告中分开表述。

**真实闭环验证**（本地临时 camp，8 个 n=8..15 实例，T=3..6 s，CPU-1）：
`claim` → 构建（单核扫描通过）→ `probe` → `eval full`（8 runs，0 失败）→ 门禁拒绝
（t=+0.00，速度领先 +0.01%，未达 2%）→ `commit` 拒绝；ledger 记录
`calib / eval / commit_refused / block_advance`。这验证了真实运行下的“无改进不被接受、失败种子作废、
新种子 block 推进”。通过路径（质量/速度/单规模）由 18 项合成单元测试覆盖。

## 5. CPU/GPU 调度与真实利用率

- **硬件**：8 物理核 / 16 逻辑线程 + RTX 4060 8 GB。`cluster/cpus.py cores 3` 把三个 agent 会话放到
  3 个**完整物理核**（两个线程都保留），pool 只使用其余 5 个物理核；agent 进程 `nice(19)`，编译、模型
  等待与数据处理不占用求解核。**不把会话放在求解核的 SMT sibling 上**：实测兄弟线程会争抢执行单元，
  固定核的计时 run 损失约 8% CPU 时间（n=1000），即使时限是 wall clock 也会影响搜索量。
- **任务级资源**：每个 run 声明 `{"cpus": N, "gpu": 0|1}`；pool 只分配 N 个不同的物理核并用
  `sched_setaffinity` 固定；GPU 任务获得独占设备（`CUDA_VISIBLE_DEVICES`），同一时刻只有一个 GPU 任务。
  每个 done 记录带 `start/elapsed/wait_s/cpu_s`、GPU 利用率与显存峰值；构建时间记在
  `priv/builds/<hash>/time.json`。
- **本机并发实测**（8 物理核，T=3 s）：4 个单核 LKH 与 1 个四核任务同时提交，5 个进程全部同时运行，
  总 wall 3.2 s；每个进程各占不同物理核（本机物理核编号 0,2,4,6 与 8,10,12,14），互不重叠，
  实测 elapsed 2.91–3.11 s，均在预算内。
- **服务器实测**（GPU 标定期间）：`nvidia-smi` 连续采样 `utilization.gpu=100%`，显存 127 MiB / 8188 MiB；
  求解进程固定在一个物理核（psr=6, affinity=6），与 LKH 的 0–3、EAX 的 4–5 不重叠。
- **GPU 独占与 CPU 并行**：服务器上的 pool 级调度测试（`tests/validate_sched.py`：4 个单核 + 1 个
  GPU 任务并发、两个 GPU 任务串行）**尚未运行**，留给下一阶段；本机已验证 5 个任务并发时各占不同
  物理核、亲和与 elapsed 正确。GPU 标定期间 `nvidia-smi` 连续采样 `utilization.gpu=100%`、
  显存 127 MiB / 8188 MiB，求解进程固定在一个物理核，与 LKH 的核不重叠。
- **调度策略**：G4 = 4 核 + GPU，S6 = 4 核，S5 = 1 核 + GPU。G4 与 S6 可同时跑；G4/S5 的 GPU 段由 pool
  串行，不会出现两个 GPU 岛排队抢占同一设备。GPU 利用率 100% 不作为有效性标准，只作诊断。
- **管理核**：pool/ctl/judge 本身几乎不占 CPU，不设专用管理核；三个 agent 会话占用 3 个完整物理核，
  pool 在剩余 5 个物理核上动态分配。G4(4 核+GPU) 与 S5(1 核+GPU) 可同时运行；S6(4 核) 在 G4 评测
  间隙运行（5 核无法同时容纳两个 4 核岛）。OS 与验证器共享时间片，`nice(19)` 保证 agent 不抢计时运行。

## 6. GPU 求解器正确性

见 1.4。补充：服务器重建后的二进制 sha256 记录在部署日志；GPU 距离为 double，验证器独立重算；
设备端绝对 deadline 防止“逐 block deadline”导致 kernel 超时；进度每 ~0.25 s 一个点。

## 7. 三个 island 的初始算法与方向

| island | 资源 | 初始算法 | 研究方向 |
|---|---|---|---|
| hetero_G4（主） | 4 物理核 + 1 独占 GPU | 已验证 LKH-3 CPU 求解器（`src/`）+ 固定 CUDA ILS 参考（`gpu_ref/`） | CPU 高质量构造 + GPU 批量搜索；GPU 并行探索 + CPU 变深精修；精英共享；批量邻域评估；异步交换 |
| hetero_S5（侦察） | 1 物理核 + 1 独占 GPU | 固定 CUDA ILS（已验证 starts 16–256） | GPU 原生搜索：批量状态、并行构造、种群、邻域、重组；以固定时间质量为标准，不以利用率为标准 |
| hetero_S6（侦察） | 4 物理核，无 GPU | 原始 LKH-3 | 多核并行搜索、精英共享、LKH/EAX 组合、候选集构造、种群；先公平验证 POPMUSIC/短 trial/GA/deadline-aware |

三岛共享 dev10 与协议；`REF_*.md`/`offers/` 由框架维护，用于岛间共享。
三棵初始树已在服务器用 judge 的官方构建路径验证：G4（LKH + `gpu_ref/`）、S5（CUDA，CPU-1 构建扫描通过）、
S6（LKH）均构建成功并生成 `bin/solver`。

**起点诊断**（dev10，T=0.4n，固定 CUDA ILS starts=64 vs LKH 最终代价）：
- 最终 gap（2 seeds 均值）：s100 0%、s200 0%、s500 +0.96%、s800 +9.08%、s1000 +1.62%；
  u100 0%、u200 0%、u500 +1.32%、u800 +2.07%、u1000 +2.22%；
- time-to-target：s100 GPU 0.4 s（LKH 0.8–1.4 s），s200 GPU 13–15 s（LKH 1.1–1.7 s），
  s500/800/1000 GPU 在预算内未达到 LKH 的最终代价。
结论：现有 CUDA ILS 是合法起点，但既不是稳定更强的算法，也不是均匀更快的算法；G4/S5 的改进空间明确。

## 8. 预期吞吐与建议总时长

### 8.1 基线实测（dev10，T=0.4n，同一执行器与验证器）

| solver | 资源 | 有效 run | 相对 LKH-1 的等规模 gap | 说明 |
|---|---|---|---|---|
| LKH-1 | 1 核 | 36/40 | 0（参照） | s500 的 4 个 run 在严格 T+0.5 下无效，见第 9 节 |
| GA-EAX-restart | 1 核 | 20/20 | 0.000% | 10/10 实例与 LKH 完全相同；无中间进度 |
| 固定 CUDA ILS（starts=64） | 1 核 + GPU | 20/20 | 等规模均值 +1.73%：n=100 0%、n=200 0%、n=500 +1.14%、n=800 +5.57%、n=1000 +1.92% | 每实例 2 seeds |
| LKH 4 起点（best-of-4） | 4 核 | 待重跑 | 待重跑 | 旧 run 受时限 bug 影响无效，修复后尚未重跑 |

LKH-1 的 36 个有效 run 代价与旧标定、EAX 完全一致（每个实例 4 seeds spread=0.000%），因此上表的
参照值可信；s500 缺失不影响其余 9 个实例。s500 在“每 trial 写最优”补丁后复测为 2/4 有效
（200.04/200.22 s，代价 3690），另 2 个 run 为 200.57/200.85 s，仍超出 T+0.5（见第 9 节）。
GPU 的 gap 是 2 seeds 的均值，按规模等权平均。

B2（上一轮 12h 实验的 G3 工作树）已用当前 adapter 在服务器构建成功（`camp/lkh_G3/enh/work/src` →
438 KB 可执行文件），可直接作为 `final_compare.py --tuned` 的输入复测；旧树只替换框架 adapter，
不改变候选自身的算法改动。

### 8.2 确定性成本与吞吐

按 0.4n 的确定性成本（ΣT=2080 s/seed）：

| 阶段 | 单岛成本 | 说明 |
|---|---:|---|
| 标定（4 seeds） | 2.31 h | 每岛；多核/GPU 任务串行 |
| eval full（候选 2 seeds） | 1.16 h | committed 基线已缓存 |
| eval full（进入新 seed block） | 2.31 h | 基线需重测 |
| probe（2 seeds × 最多 8 实例） | 0.7–1.1 h | 快速淘汰 |

三岛并发时 5 个求解核 + 1 GPU：G4(4 核+GPU) 与 S5(1 核+GPU) 可同时跑，**S6(4 核) 不能与 G4 同时
评测**，只能在 G4 的模型/编译间隙或 G4 结束后运行；GPU 在 G4/S5 之间串行。扣除 2.31 h 标定后，
每岛的 eval 容量上限：

| 总时长 | 每岛可用求解时间 | eval full（基线已缓存） | eval full（新 seed block） |
|---|---:|---:|---:|
| 12 h | 9.7 h | 4–8 | 4 |
| 36 h | 33.7 h | 14–29 | 14 |
| 48 h | 45.7 h | 19–39 | 19 |

GPU 岛还要共享唯一设备：若 G4 与 S5 同时持续评测，两者合计的 GPU 时间约为单岛容量的 1.5–2 倍，
实际次数按 GPU 占比分摊（约各减半）。S6 与 G4 互斥，实际次数也约为表中一半。以上未计模型与编译
等待，实际再打 10–20% 折扣。
12 h 只能支持每岛 3–6 次 eval，不足以形成可发表的结论。

**建议**：正式实验 48 h（最少 36 h），而不是 12 h；不降低单实例预算。若审阅后仍要 12 h，
则只能把目标限定为“每岛 3–5 个候选的初步验证”，不足以支撑论文结论。

## 9. 未解决问题与风险

1. **质量饱和**：n≤1000、0.4n 下 LKH 已收敛到同一代价；质量门禁无信号。需要审阅是否接受“以 time-to-target
   为主”的评价，或改用更难的实例族（需先做公平的试点，不能按 LKH 表现挑选）。
2. **中间进度点独立性问题**：最终代价总是独立重算；候选的中间进度点由求解器写出，只有 LKH 适配器
   逐点重算。已在最终对比中加入**关键时刻重跑确认**（`final_compare.py --confirm N`：对最大的 N 个
   领先按“命中时刻 + 2 s”重跑并独立验证 tour）；演化门禁的速度路径仍只依赖流式曲线，因此若门禁以
   速度接受候选，最终测试必须开启该确认。
3. **EAX 预算语义**：GA-EAX-restart 内部按 CPU 秒停止，且只在结束/SIGTERM 时输出 tour；适配器在
   T-0.25 s 发 SIGTERM，保证 wall-clock 预算，但它没有中间进度，不能参与 time-to-target 结论。
4. **GPU 非确定性**：并行归约/调度可能带来 run-to-run 差异；门禁用配对种子与标准误，但需在正式报告中
   单独说明。
5. **TSPLIB 覆盖**：只接受已实现的 EUC_2D/CEIL_2D 等距离类型；不支持的类型不进入正式测试。
6. **严格时限下 LKH 的输出粒度（s500）**：LKH 只在 trial 之间写 tour，s500 的 trial 约 1.4 s，
   最后一个 trial 的最优 tour 可能落在 T 之后。适配器已改为每个 trial 结束写当前最优并快照，但
   4-seed 复测仍有 2/4 在 T+0.5 之外（200.57 s / 200.85 s），因此 s500 的 LKH 基线暂时缺失。
   可选修法：(a) 在 T 时刻直接从 LKH 内存的 `BestTour` 快照（需要在 `LKHmain` 中把内存 tour 交给
   适配器）；(b) 单独放宽 s500 的容差——需要你决定，未擅自调整阈值。
7. **未完成项**：4 核多起点基线（约 70 分钟）、服务器 pool 调度测试（约 1 分钟）、最终测试的
   `--confirm`/`--ablate` 实跑，均留给下一阶段。

## 10. 提交与报告链接

- commit：https://github.com/fynngwu/EpicCO/commit/6508e37cb54e4fd711af79c5ff733d04810cf22d
- 分支：https://github.com/fynngwu/EpicCO/tree/hetero-tsp-prep
- 分支名：`hetero-tsp-prep`（独立于官方 main；未修改官方仓库）
- fork：`fynngwu/EpicCO`
- 本报告：`docs/hetero-tsp-prep-report.md`
- 协议：`docs/hetero-tsp-protocol.md`
- 上一轮 LKH 实验：分支 `lkh-tsp-12h`，commit `bb36e50`
