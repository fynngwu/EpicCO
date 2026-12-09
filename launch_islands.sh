#!/usr/bin/env bash
set -eo pipefail

cd "$HOME/epicco"
export SE_ROOT="$(pwd -P)"
source cluster/env.sh

eval "$(python3 cluster/cpus.py 6)"
export SE_POOL="$SE_ROOT/pool"

mkdir -p logs

# 防止重复启动
exec 9>logs/islands.lock
flock -n 9 || exit 1

# 确认旧任务池空闲
if find pool/queue pool/running \
    -name '*.json' -print -quit | grep -q .; then
    echo "[ERROR] 旧任务池仍有任务"
    exit 1
fi

# 重启旧任务池，避免 CPU 重叠
OLD_PID=$(python3 -c \
    'import json; print(json.load(open("pool/pool.info"))["pid"])')

if kill -0 "$OLD_PID" 2>/dev/null; then
    ps -p "$OLD_PID" -o args= | \
        grep -F "framework/pool.py $SE_POOL" >/dev/null
    kill -TERM "$OLD_PID"
    for i in {1..30}; do
        kill -0 "$OLD_PID" 2>/dev/null || break
        sleep 1
    done
    if kill -0 "$OLD_PID" 2>/dev/null; then
        echo "[ERROR] 旧任务池未退出"
        exit 1
    fi
fi

rm -f pool/STOP pool/pool.hb

python3 -u framework/pool.py "$SE_POOL" \
    > logs/island_pool.log 2>&1 &

sleep 3
cat pool/pool.info
test -s pool/pool.hb

# 三个岛同时进行基线校准
ISLANDS=(cvrp_G3 cvrp_S5 cvrp_S6)
PIDS=()

for island in "${ISLANDS[@]}"; do
    C="$SE_ROOT/camp/$island"

    python3 framework/set_opts.py "$C" \
        pool="$SE_POOL" budget_h=12

    rm -f "$C/STOP"

    (
        if ! grep -q "mean over seeds" \
            "$C/logs/calib.out" 2>/dev/null; then

            echo "[$island] 开始基线校准"

            python3 -u framework/judge.py "$C" calib \
                > "$C/logs/calib.out" 2>&1
        fi

        grep -q "mean over seeds" "$C/logs/calib.out"
        echo "[$island] 校准完成"
    ) &

    PIDS+=("$!")
done

for pid in "${PIDS[@]}"; do
    wait "$pid"
done

echo "[OK] 所有研究岛校准完成"

# 启动三个研究岛，分别使用两个 Agent 核心
PIDS=()
CPU_GROUPS=("18,19" "20,21" "22,23")

for i in 0 1 2; do
    island="${ISLANDS[$i]}"
    C="$SE_ROOT/camp/$island"

    SE_SESSION_CPUS="${CPU_GROUPS[$i]}" \
        python3 -u framework/drive.py "$C" \
        > "$C/logs/drive.out" 2>&1 &

    PIDS+=("$!")
    echo "[START] $island PID=$!"
done

wait
