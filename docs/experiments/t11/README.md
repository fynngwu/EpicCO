# T11 审计与复现

[中文报告](../T11-report.zh-CN.md)

- `inventory.json` 记录官方对称 TSP 全量包中每个 `.tsp.gz` 的文件头、解压后哈希与纳入标记。`provenance.json` 记录输入来源、快照哈希、求解器和 T10 结果哈希。
- `baseline-summary.csv` 每行对应一个实例和种子，含完整墙钟、首个有效巡回、首次观测到最终成本的墙钟、最终成本、Gap、停止原因和 LKH 自报阶段耗时。`selection.csv` 汇总逐实例的跨种子表现。
- `coordinate-overlaps.csv` 记录精确坐标重叠达到较小实例去重后点数 10% 的实例对，为同组划分提供依据。
- 各阶段目录含原始 JSONL、运行配置、日志，以及 `runs.tar.zst` 中的参数、最终巡回、墙钟清单、逐次巡回快照和原版 LKH 日志。T10 种子 1 的原始证据位于 [T10 baseline](../t10/baseline/)。

## 独立核验发布结果

从仓库根目录运行。需要 Python 3.10+ 和 `zstd`，以及对数据集公开下载地址的访问。

```bash
audit_root=$(mktemp -d)
cp -a docs/experiments/t11/. "$audit_root/"
mkdir -p "$audit_root/instances" "$audit_root/t10-baseline"
cp docs/experiments/t10/baseline/results.jsonl "$audit_root/t10-baseline/"
tar -I zstd -xf docs/experiments/t10/baseline/runs.tar.zst -C "$audit_root/t10-baseline"
(cd "$audit_root" && sha256sum -c archives.sha256)
for archive in "$audit_root"/*/runs.tar.zst; do
    tar -I zstd -xf "$archive" -C "$(dirname "$archive")"
done
python3 - "$audit_root" <<'PY'
import gzip
import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

root = Path(sys.argv[1])
def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read()

source = json.loads((root / "provenance.json").read_text())
archive = fetch(source["archive"])
assert hashlib.sha256(archive).hexdigest() == source["archive_sha256"]
with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
    for row in json.loads((root / "inventory.json").read_text()):
        if row["eligible"]:
            payload = gzip.decompress(bundle.extractfile(row["member"]).read())
            (root / "instances" / (row["name"] + ".tsp")).write_bytes(payload)
supplement = root / "supplement-inventory.json"
if supplement.exists():
    for row in json.loads(supplement.read_text()):
        (root / "instances" / (row["name"] + ".tsp")).write_bytes(fetch(row["url"]))
PY
python3 docs/experiments/t11/audit.py "$audit_root" "$audit_root/t10-baseline" "$audit_root/recomputed"
diff -u docs/experiments/t11/baseline-summary.csv "$audit_root/recomputed/baseline-summary.csv"
diff -u docs/experiments/t11/selection.csv "$audit_root/recomputed/selection.csv"
diff -u docs/experiments/t11/coordinate-overlaps.csv "$audit_root/recomputed/coordinate-overlaps.csv"
```

复核脚本按坐标重新计算每个巡回的闭合长度，并校验节点访问的完整性、各次改进的时间及最终成本。`first_final_cost_s` 使用有效巡回快照的观测时间，采样间隔约 50 毫秒。发生墙钟截断时，`wall_s` 记为 600 秒，并通过 `deadline_hit` 标记。`observed_exit_s` 包括发出终止信号后观察到进程退出的延迟。

## 使用原版 LKH-2 重跑

将脚本复制到与完整 T10 `t10-stock/` 目录同级的 `t11-hard/`。在 `t11-hard/source/` 保存 `provenance.json` 指向的官方归档、参考值和索引页面。求解器从 T10 的基线构建目录读取并核对二进制哈希。以下命令使用未改动的 EpicCO CPU Pool 和墙钟协议。

```bash
bash /path/to/t11-hard/run.sh /path/to/t11-hard /path/to/epicco
```

补充批次的可选参数依次为两位批次号和一个或多个 `world/实例名` 或 `vlsi/实例名`。先完成 TSPLIB 阶段，再运行补充批次。服务器原件位于 `gpu-server:~/epicco-research/common/tsp-baseline/experiments/t11-hard/`。
