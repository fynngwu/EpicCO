# T09 审计材料

[中文研究报告](../T09-report.zh-CN.md) · [启动记录](../T09.md)

| 文件 | 内容 |
|---|---|
| [freeze.json](freeze.json)、[v0-files.sha256](v0-files.sha256) | 冻结决策、原版文件哈希 |
| [candidates/index.csv](candidates/index.csv)、[`candidates/*.patch`](candidates/) | Judge 构建树、纯源码哈希、批次号、九个候选相对于 v0 的源码补丁 |
| [development/](development/) | 台账、驱动与 Judge 日志、Token 统计、13 批结果、求解清单、原始运行归档 |
| [held-out/](held-out/) | 测试配置、60 条运行记录、30 个配对、逐实例表、最终巡回与校验快照归档 |
| [operator/](operator/) | 截止时间、原收尾脚本及恢复脚本、运行日志、构建核验及服务器完整归档校验和 |

## 复核候选源码

按仓库 [LKH 基线说明](../../../README.md#lkh-2-tsp-baseline)获取并校验官方版本。

```bash
# 在独立提取的 LKH-2.0.12 目录执行，先核对未改动的基线。
sha256sum -c /path/to/EpicCO/docs/experiments/t09/v0-files.sha256
git apply --unidiff-zero /path/to/EpicCO/docs/experiments/t09/candidates/v8.patch
```

每份补丁从原版开始应用。纯源码 SHA-256 按 `v0-files.sha256` 中的路径顺序，依次输入 UTF-8 相对路径、一个 NUL 字节、该文件 SHA-256 的 32 字节二进制值。Judge 的短树哈希采用框架原算法，还可能计入构建残留。全部 9 份补丁已经重建核对。

## 复核留出结果

从仓库根目录执行以下命令。准备脚本会从 TSPLIB 获取并核对固定输入。原始求解日志、参数文件、验证过的最终巡回及观察者快照保存在压缩档。复核脚本会按归档内相对位置查找原来用绝对路径记录的快照。

```bash
audit_tmp=$(mktemp -d)
SE_ROOT="$audit_tmp" python3 framework/prepare_tsp_experiment.py
(cd docs/experiments/t09 && sha256sum -c published-archives.sha256)
tar -I zstd -xf docs/experiments/t09/held-out/runs.tar.zst -C "$audit_tmp"
python3 docs/experiments/t09/audit_holdout.py \
  "$audit_tmp/common/tsp-baseline/t06/test/instances" "$audit_tmp/runs"
```

## 读取完整私有归档

实验主机 `gpu-server` 上的 `~/epicco-research/common/tsp-baseline/experiments/t09-hetero/` 保留了原始工作树、候选和本地探针、日志及留出证据。进入实验目录后可直接核对 `sha256sum -c development.tar.zst.sha256`。归档还含运行时私有会话资料和完整上游源码，GitHub 上的逐次结果、巡回与候选补丁可独立复核主要结论。
