#!/usr/bin/env bash
#
# Replay each trial's final AFL++ queue through the common LLVM coverage
# build and write trials/<config>/trial<N>/coverage.json (llvm-cov summary).
# Inputs are replayed independently from the warmed-up vehicle, so branches
# that need state carried across persistent-mode iterations are not counted.
#
# Config: LLVM_SUFFIX (-14), COV_INSTANCE (SITL instance, default 40)
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$HERE/configs.sh"
: "${LLVM_SUFFIX:=-14}"
: "${COV_INSTANCE:=40}"
COV_BIN="$EXP_ROOT/bin/coverage"
[[ -x "$COV_BIN" ]] || { echo "no coverage build; run ./build.sh" >&2; exit 1; }

for dir in "$EXP_ROOT"/trials/*/trial*/; do
    queue="$dir/findings/default/queue"
    [[ -d "$queue" ]] || { echo "skip $dir (no queue)"; continue; }
    [[ -s "$dir/coverage.json" ]] && { echo "skip $dir (done)"; continue; }
    echo "==> $dir ($(find "$queue" -maxdepth 1 -type f -name 'id:*' | wc -l) inputs)"
    rm -rf "$dir/cov"; mkdir -p "$dir/cov/work"
    # %m: every forked child merges into one raw profile.
    (cd "$dir/cov/work" && find "$queue" -maxdepth 1 -type f -name 'id:*' -print0 | sort -z |
        LLVM_PROFILE_FILE="$dir/cov/replay-%m.profraw" AP_FUZZ_INSTANCE=$COV_INSTANCE \
        xargs -0 "$COV_BIN" > "$dir/cov/replay.log" 2>&1)
    "llvm-profdata$LLVM_SUFFIX" merge -sparse -o "$dir/cov/queue.profdata" "$dir"/cov/*.profraw
    "llvm-cov$LLVM_SUFFIX" export -summary-only -instr-profile "$dir/cov/queue.profdata" \
        "$COV_BIN" > "$dir/coverage.json"
    rm -f "$dir"/cov/*.profraw
done
