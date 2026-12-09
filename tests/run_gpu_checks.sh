#!/usr/bin/env bash
# GPU-side acceptance test. Run inside the GPU container, from the project root.
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"

echo "=== device ==="
nvidia-smi --query-gpu=index,name,memory.total,driver_version,compute_cap --format=csv,noheader
nvcc --version | tail -2

ARCH="${TSP_ARCH:-sm_$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1 | tr -d '.')}"
echo "=== build ($ARCH) ==="
make -C upstream/tsp_gpu clean >/dev/null 2>&1 || true
make -C upstream/tsp_gpu ARCH="$ARCH"

echo "=== correctness + real GPU use ==="
python3 tests/validate_gpu.py --solver upstream/tsp_gpu/solver --time 5

echo "=== resource view ==="
nvidia-smi --query-gpu=index,utilization.gpu,memory.used,memory.total --format=csv
echo "report: tests/gpu_report.json"
