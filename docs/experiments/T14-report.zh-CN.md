# T14 自主研发启动前配置

2026-12-10。T14 使用冻结的 T12 数据划分与评估协议，以原版 LKH-2.0.12 多轮搜索作为初始版本。RTX 4060 服务器已打通 Claude Code 经本机 WB2API 调用 DSF 的链路。本次执行了短诊断和运行机制测试，正式研发和独立终评尚未启动。

## 研发提示与反馈

新版提示词把 T13 的实测作为起点。大实例的首解主要受 Ascent 影响，部分中型实例仍有数百秒用于搜索。提示词引导 Agent 先设计整条搜索流程和 CPU/GPU 分工，再用固定快照、小输入和配对运行验证，逐步迁移计算。优先考察状态常驻、批处理、传输与同步成本，也可重新设计 1-tree、候选集、异构多起点和局部搜索。原版 LKH 接口、单 CPU 核资源约束和独立巡回验收继续适用。[研发提示词](../../framework/prompts/enhance_tsp_hetero.md) · [T13 研究报告](T13-report.zh-CN.md)

| Judge 命令 | 实例与预算 | 适用场景 |
| --- | --- | --- |
| `diagnose quick` | `d2103`，30 秒 | 构建、首解、明显退化 |
| `diagnose search` | `rl5934`，90 秒 | 预处理后搜索轨迹 |
| `diagnose large` | `usa13509`，240 秒 | 大例首解与早期质量 |

三档使用开发种子 `1`，按同一预算对照工作树与已接受版本，并复用 Pool 分配及巡回验收。结果包含首解、末次改进、终点成本、完整的已验证改进轨迹和求解日志，写入 `runs/diagnostic_*/`。可以用 `diagnose --async <档位>` 提交，再按请求 ID 查询。Judge 顺序处理请求，已运行的正式评估继续执行。短诊断独立于正式缓存和版本判定。版本接受继续要求 10 个开发实例、3 个冻结开发种子、每次 600 秒的正式配对评估。正式门槛和独立测试清单沿用 T12。[T12 协议](T12-report.zh-CN.md)

## 强基线与启动

T14 的 v0 保留锁定的原版源码，求解参数与 `lkh2-multi` 一致。原版共享一次预处理，之后以 `RUNS=10000` 连续搜索，设置 `TOTAL_TIME_LIMIT=600` 和 `STOP_AT_OPTIMUM=NO`，以外部 600 秒墙钟为最终截止。Agent 可以在源码中重设预算分配、起点、扰动与合并策略，应尽早发布有效巡回并持续提交改进。冻结 T14 候选后，终评准备器也应传入 `--profile t14`，使候选继续接收研发时的默认参数。

本地用户服务 `epicco-wb2api-tunnel.service` 已启用，复用 `gpu-server` SSH 路由，将远端 `127.0.0.1:17863` 转发至本机 `127.0.0.1:7863`，断线后重连。Claude Code 在 PRoot 内使用 Anthropic Messages 和别名 `cn:deepseek-v4.1-flash`。远端凭据存于仓库之外的 `~/.config/epicco/wb2api-token`，权限为 `0600`。运行期间需要本地电脑、用户会话、WB2API 与 SSH 链路保持可用。

需要正式启动时，在 RTX 4060 的 `~/epicco-research` 运行以下命令。开发数据可用 T11 留存原文件预先准备，准备器会校验锁定的源码和数据哈希。

```bash
test -f common/tsp-baseline/t14/development/task.json || \
  python3 framework/prepare_tsp_t12.py development --profile t14 \
    --instances common/tsp-baseline/experiments/t11-hard/instances
bash framework/tsp_experiment.sh start tsp-t14 t14
bash framework/tsp_experiment.sh status tsp-t14 t14
bash framework/tsp_experiment.sh logs tsp-t14 t14
```

T14 从首次启动计 12 小时墙钟，含校准与等待。同名恢复沿用固定截止时间。截止前 25 秒触发正常 STOP，systemd 同时对服务及其子进程实施硬截止。Driver 继续以最长 3 小时切换 Claude Code 会话，通过 `NOTES.md`、工作树、请求 ID、评估报告和版本状态接续。Agent 会话、Judge、Pool 和版本决策分别可从 `logs/`、`pool.log`、`priv/ledger.jsonl` 与 `enh/work/runs/` 核查。

## 实机核验

- 通过已认证的 WB2API Anthropic 接口确认实际响应模型为 `deepseek-v4.1-flash`。远端有工具权限的 Claude Code 会话写入工作笔记，另一全新会话读取并返回原标记。两次会话的实验日志均通过凭据扫描。
- RTX 4060 Laptop GPU 上实测 8 个物理 CPU 核，2 核留给 Agent，6 个单核 Pool 槽。CPU 探针只见 1 个逻辑 CPU 且 CUDA 隐藏，两路独立的 `sm_89` CUDA 探针在私有 MPS 下同时完成，并分别返回正确的设备计算结果。
- `d2103` 在 30 秒配对诊断中，两份不同树哈希的临时对照均产生了成本 80,494 的合法巡回，首解约 1.9 秒，均到达外部截止。另核对了原版多轮参数、正式开发的 30 项运行计划、短档缓存隔离和 Judge 对短档提交的拒绝。
- 用 4 秒远端 systemd 服务检验了截止时回收另起会话的子进程。12 小时实跑、600 秒正式评估和独立终评留待正式研发阶段。
