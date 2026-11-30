#!/usr/bin/env bash
#
# Run TRIALS x HOURS-long single-core trials of every configuration in
# configs.sh, PARALLEL at a time, each pinned to its own CPU with its own
# findings/work directory under $EXP_ROOT/trials/<config>/trial<N>/.
# Trials whose directory already exists are skipped, never resumed.
#
#   ./run_trials.sh                    # everything
#   ./run_trials.sh shmem persistent   # just these configs
#
# Config: HOURS (6), TRIALS (2), PARALLEL (6), FIRST_CPU (0), TIMEOUT (1000 ms)
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
source "$HERE/configs.sh"
: "${PARALLEL:=6}"
: "${FIRST_CPU:=0}"
: "${TIMEOUT:=1000}"
export TIMEOUT
: "${SECS:=$((HOURS * 3600))}"  # SECS overrides HOURS (short test runs)
if (($#)); then SEL=("$@"); else SEL=("${CONFIGS[@]}"); fi
(( PARALLEL + FIRST_CPU <= $(nproc) )) || { echo "PARALLEL+FIRST_CPU exceeds $(nproc) CPUs" >&2; exit 1; }

# Trial-major order, so each batch mixes configurations rather than running
# all trials of one config side by side.
JOBS=()
for ((t = 1; t <= TRIALS; t++)); do
    for c in "${SEL[@]}"; do
        [[ -n "${CFG_BIN[$c]:-}" ]] || { echo "unknown config: $c" >&2; exit 1; }
        JOBS+=("$c:$t")
    done
done

run_one() {  # run_one <config> <trial> <slot>
    local c=$1 t=$2 slot=$3 dir="$EXP_ROOT/trials/$1/trial$2"
    local bin="$EXP_ROOT/bin/${CFG_BIN[$c]}" mut=""
    [[ -n "${CFG_MUT[$c]:-}" ]] && mut="$EXP_ROOT/bin/${CFG_MUT[$c]}"
    mkdir -p "$dir"
    {
        echo "config=$c"; echo "trial=$t"; echo "cpu=$((FIRST_CPU + slot))"
        echo "binary=$bin"; echo "binary_sha256=$(sha256sum "$bin" | cut -d' ' -f1)"
        echo "mutator=$mut"; echo "ardupilot=$(cat "$EXP_ROOT/bin/ardupilot_commit")"
        echo "timeout_ms=$TIMEOUT"; echo "seconds=$SECS"; echo "started=$(date -Is)"
    } > "$dir/meta"
    # Instances 0..PARALLEL-1 keep concurrent SITL UDP ports apart.
    env BIN="$bin" FINDINGS="$dir/findings" WORK="$dir/work" INSTANCE=$slot \
        AFL_NO_UI=1 ${mut:+AFL_CUSTOM_MUTATOR_LIBRARY="$mut"} \
        "$REPO/fuzz/run_fuzz.sh" fuzz_handle_message -- -V "$SECS" -b $((FIRST_CPU + slot)) \
        > "$dir/afl.log" 2>&1 || echo "trial $c/$t exited $? (see $dir/afl.log)" >&2
    echo "finished=$(date -Is)" >> "$dir/meta"
}

for ((i = 0; i < ${#JOBS[@]}; i += PARALLEL)); do
    for ((s = 0; s < PARALLEL && i + s < ${#JOBS[@]}; s++)); do
        c=${JOBS[i+s]%:*}; t=${JOBS[i+s]#*:}
        if [[ -e "$EXP_ROOT/trials/$c/trial$t" ]]; then echo "skip $EXP_ROOT/trials/$c/trial$t"; continue; fi
        echo "$(date +%T) start $c/trial$t on cpu $((FIRST_CPU + s))"
        run_one "$c" "$t" "$s" &
    done
    wait
done
echo "done. Next: ./coverage.sh && ./triage.sh && ./report.py"
