# T16 正式自主算法研发启动简报

2026-12-10 16:15:18（北京时间），`tsp-t16` 已在 RTX 4060 Laptop GPU 服务器上启动。固定截止时间为 **2026-12-11 04:15:18（北京时间）**。12 小时从启动计，包含校准与中断，使用既有 `t14` 运行配置。框架与研发提示词基于 `82067a9`。

## 启动核验

- 本地 `epicco-wb2api-tunnel.service` 已启用且在线，复用 `gpu-server` SSH 路由。远端 `127.0.0.1:17863` 仅监听回环。Claude Code 2.1.336 在远端 PRoot 中经 WB2API 完成了真实读文件工具请求，返回模型为 `deepseek-v4.1-flash`。
- 已复核 T12 的 10 个冻结开发实例及原版源码 SHA-256。v0 的 Judge 树哈希为 `a437b328f0d0838b`，运行参数与原版多轮强基线一致，使用种子 `1, 20001, 40001`，每次求解上限 600 秒。研发只挂载开发集。评估协议与版本接受门槛沿用 T12。
- RTX 4060 的 CUDA 工具链为 12.4。两颗物理核分配给 Agent，6 个单核槽分配给 Pool，CUDA 任务最多占用两个私有 MPS 槽。初次检查确认 Pool 心跳、MPS 和正式 systemd 服务均在线，30 个多轮 v0 校准作业已经提交，6 个正在运行。
- v0 校准按现有流程占用六个 CPU 槽，GPU 在 CPU-only 校准期间空闲。

## 进入研发循环

正式 v0 校准耗时 **3,008 秒**，30 次运行全部通过，三种子的开发集平均 Gap 为 **0.0496%**。Driver 和 Judge 于 **17:05:31（北京时间）**启动，Claude Code 正式会话 `enh_001` 随即开始。17:05:42 从真实会话日志确认了 `deepseek-v4.1-flash` 的响应和成功的工具调用。已接受版本为 v0 `a437b328f0d0838b`。固定截止为 12 月 11 日 04:15:18。

## 状态与操作

以下命令在本机执行。

**查询状态与资源**

```bash
ssh gpu-server 'cd ~/epicco-research && systemctl --user is-active epicco-t14-tsp-t16.service; cd ~/epicco-research && bash framework/tsp_experiment.sh status tsp-t16 t14'
```

**实时查询校准、研发、Judge 和版本日志**

```bash
ssh -t gpu-server 'cd ~/epicco-research/common/tsp-baseline/experiments/tsp-t16 && tail -n 30 -F camp/tsp-t16/logs/calib.out camp/tsp-t16/logs/drive.log camp/tsp-t16/logs/judge.log camp/tsp-t16/priv/ledger.jsonl pool.log'
```

启动与 Pool 服务事件也可用 `journalctl --user-unit epicco-t14-tsp-t16.service` 在远端查看。校准完成前，Driver 和 Judge 会话日志尚未生成。退出实时日志查看后，服务继续运行。

**停止**

```bash
ssh gpu-server 'cd ~/epicco-research && bash framework/tsp_experiment.sh stop tsp-t16 t14'
```

**恢复**

```bash
ssh gpu-server 'cd ~/epicco-research && bash framework/tsp_experiment.sh start tsp-t16 t14'
```

等待旧服务退出后再恢复。同名恢复沿用已保存的版本、工作树、驱动状态与固定截止时间。若停止时有未完成的评估，可查日志并重新提交。远端 systemd 用户服务会跨 SSH 断开继续运行。本地反向隧道断开后自动重连，研发 API 依赖本机 WB2API 与用户会话可用。

## 记录与截止

远端工作目录为 `~/epicco-research/common/tsp-baseline/experiments/tsp-t16`。其中保留校准和 Pool 日志、Claude Code 会话记录、已验巡回与评估报告、候选构建、版本账本、已接受源码，以及 Agent 放在 `NOTES.md` 中的假设、失败结果与下一步。截止前 25 秒由现有机制发出停止信号，systemd 负责硬截止并回收服务子进程。
