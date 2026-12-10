# T10 审计材料

[中文研究报告](../T10-report.zh-CN.md)

| 路径 | 用途 |
|---|---|
| [config.json](config.json) | 官方来源、实例与源码哈希、参考最优值、分档、种子和预算 |
| [source-provenance.txt](source-provenance.txt) | 服务器固化包及上游同名包的实际哈希和文件差异 |
| [baseline/](baseline/) | 正式实验的 spec、环境、调度配置、原始 JSONL、求解和快照归档 |
| [profile/](profile/) | 单独 gprof 构建的日志、五条诊断记录、函数和调用图、原始采样归档 |
| [baseline-summary.csv](baseline-summary.csv) · [quality-traces.csv](quality-traces.csv) | 逐实例指标及通过校验的完整改进轨迹 |
| [run.sh](run.sh) · [profile.sh](profile.sh) · [analyze.py](analyze.py) | 复现基线、采样和独立复核 |

## 复核已发布的正式结果

在仓库根目录执行下面的命令。TSPLIB 输入从配置中的官方地址取得，并用固定哈希核对。快照日志里的原服务器绝对路径会映射到解包目录中的巡回文件。

```bash
t10_audit=$(mktemp -d)
mkdir -p "$t10_audit"/{baseline,instances}
cp docs/experiments/t10/config.json "$t10_audit/"
cp docs/experiments/t10/baseline/results.jsonl "$t10_audit/baseline/"
(cd docs/experiments/t10 && sha256sum -c archives.sha256)
tar -I zstd -xf docs/experiments/t10/baseline/runs.tar.zst -C "$t10_audit/baseline"
python3 - "$t10_audit" <<'PY'
import gzip
import json
import sys
import urllib.request
from pathlib import Path

root = Path(sys.argv[1])
config = json.loads((root / "config.json").read_text())
for band in config["bands"]:
    for row in band["instances"]:
        with urllib.request.urlopen(row["url"], timeout=30) as response:
            payload = gzip.decompress(response.read())
        (root / "instances" / (row["name"] + ".tsp")).write_bytes(payload)
PY
python3 docs/experiments/t10/analyze.py "$t10_audit" "$t10_audit/tables"
```

传入 `--plot` 可用 Matplotlib 绘出同一张质量轨迹图。

## 重新运行

将 `config.json`、`run.sh`、`profile.sh` 和 `profile.py` 放到 GPU 服务器独立的 T10 目录，将构建时使用的 LKH 包及提取目录放在 EpicCO 的 `common/tsp-baseline/` 下。核对 `config.json` 的固化 SHA-256，使用至少 8 个物理核可用的环境。

```bash
bash /path/to/t10/run.sh /path/to/t10 /path/to/epicco
bash /path/to/t10/profile.sh /path/to/t10 /path/to/epicco
```

完整原件位于 `gpu-server:~/epicco-research/common/tsp-baseline/experiments/t10-stock/`。gmon 二进制样本可以在服务器上与归档的对应 gprof 求解器配对复读。
