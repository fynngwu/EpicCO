set -euo pipefail
umask 077
cd "$HOME/epicco-research"
name=t09-hetero
data="$PWD/common/tsp-baseline"
export SE_ROOT="$data/experiments/$name"
export SE_POOL="$SE_ROOT/pool"
export SE_OPENCODE_GO_TOKEN_HELPER="$data/opencode-go-token-helper"
camp="$SE_ROOT/camp/$name"
[[ $(git rev-parse HEAD) == 241082f12827e950a9f25b08dce35d26d333ea34 ]]
[[ -z $(git status --porcelain --untracked-files=no) ]]
eval "$(python3 cluster/cpus.py 2)"
[[ $SE_NPOOL == 6 ]]
[[ $(find "$data/t06/development/instances" -maxdepth 1 -name '*.tsp' | wc -l) == 10 ]]
[[ ! -e "$SE_ROOT" ]]
mkdir -m 700 "$SE_ROOT"
python3 framework/setup_camp.py "$name" framework/tasks/tsp_lkh2_formal.json --no-fresh \
    "upstream=$data/LKH-2.0.12" "train_dir=$data/t06/development/instances" \
    "bks=$data/t06/development/bks.json" gpu_slots=2 gpu_mps=true
diff -qr "$data/LKH-2.0.12/SRC" "$camp/priv/versions/v0/src/SRC"
cmp "$data/LKH-2.0.12/README.txt" "$camp/priv/versions/v0/src/README.txt"
started=$(date +%s)
deadline=$((started + 43200))
reserve=$((deadline - 5400))
stop=$((deadline - 20))
calendar=$(date -u -d "@$stop" '+%Y-%m-%d %H:%M:%S UTC')
deadline_local=$(TZ=Asia/Shanghai date -d "@$deadline" '+%Y-%m-%d %H:%M:%S %Z')
reserve_local=$(TZ=Asia/Shanghai date -d "@$reserve" '+%Y-%m-%d %H:%M:%S %Z')
printf '%s\n' "$started" >"$SE_ROOT/started.epoch"
printf '%s\n' "$deadline" >"$SE_ROOT/deadline.epoch"
printf '%s\n' "$reserve" >"$SE_ROOT/final-eval-reserve.epoch"
{
    printf -- '- T09 operator cutoff: %s (Asia/Shanghai, epoch %s). Check the wall clock before submitting any long evaluation. The Agent-time counter is independent.\n' "$deadline_local" "$deadline"
    printf -- '- Reserve the final 90 minutes starting %s (epoch %s) for the last paired full evaluation and version decision. A two-CUDA-tree full pair can take about 69 minutes before build and dispatch overhead. By the start of this window, finish screening and submit any last promising full evaluation that can finish before cutoff. Collect the result, commit only if the existing gate passes, and document the outcome. Allow time for the decision.\n' "$reserve_local" "$reserve"
} >"$camp/enh/work/NOTICES.md"
systemd-run --user --unit=epicco-t09-cutoff --on-calendar="$calendar" \
    --timer-property=AccuracySec=1s "$PWD/framework/tsp_experiment.sh" stop "$name"
systemd-run --user --unit=epicco-t09 --working-directory="$PWD" \
    --property=RuntimeMaxSec=12h --property=TimeoutStopSec=5s \
    --setenv="SE_OPENCODE_GO_TOKEN_HELPER=$SE_OPENCODE_GO_TOKEN_HELPER" \
    --setenv=SE_POOL_CUDA_MPS=1 --setenv=SE_POOL_CUDA_SLOTS=2 \
    "$PWD/framework/tsp_experiment.sh" start "$name"
printf 'started_epoch=%s reserve_epoch=%s deadline_epoch=%s\n' "$started" "$reserve" "$deadline"
