#!/usr/bin/env bash
#
# Build every binary the experiment needs into $EXP_ROOT/bin, all from the
# same ArduPilot commit and build settings:
#   stdin       original harness (git revision b64c18e, reads stdin)
#   shmem       fuzz/variants/fuzz_handle_message_shmem.cpp
#   persistent  fuzz/variants/fuzz_handle_message_persistent.cpp
#   oracles     fuzz/harness (shmem + vehicle-state checks)
#   coverage    shmem harness, plain clang + LLVM source coverage, replays many
#               inputs per boot (separate checkout: $AP_FUZZ_ROOT/ardupilot-cov)
#   mutator_v1.so / mutator_v2.so   AFL++ custom mutators
#
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
source "$HERE/configs.sh"
BIN="$EXP_ROOT/bin"
STAGE="$EXP_ROOT/stage"
mkdir -p "$BIN"

# stage <name> <harness.cpp>: a harness dir with the shared wscript and params.
stage() {
    rm -rf "$STAGE/$1"; mkdir -p "$STAGE/$1"
    cp "$REPO/fuzz/harness/fuzz_handle_message/"{wscript,fuzz_overrides.parm} "$STAGE/$1/"
    cp "$2" "$STAGE/$1/fuzz_handle_message.cpp"
}
build() {  # build <name> [env...]
    local name=$1; shift
    env HARNESS_SRC="$STAGE/$name" OUT_BIN="$BIN/$name" "$@" "$REPO/fuzz/build_ardupilot.sh"
}

mkdir -p "$STAGE"
git -C "$REPO" show b64c18e:fuzz/harness/fuzz_handle_message/fuzz_handle_message.cpp > "$STAGE/stdin.cpp"
stage stdin      "$STAGE/stdin.cpp"
stage shmem      "$REPO/fuzz/variants/fuzz_handle_message_shmem.cpp"
stage persistent "$REPO/fuzz/variants/fuzz_handle_message_persistent.cpp"
stage oracles    "$REPO/fuzz/harness/fuzz_handle_message/fuzz_handle_message.cpp"
stage coverage   "$REPO/fuzz/variants/fuzz_handle_message_shmem.cpp"
python3 "$HERE/make_coverage_harness.py" "$STAGE/coverage/fuzz_handle_message.cpp"

# The four fuzzing builds share one checkout; each only recompiles the harness.
for name in stdin shmem persistent oracles; do build "$name"; done
build coverage COVERAGE=1 USE_ASAN=0 ARDUPILOT_DIR="$AP_FUZZ_ROOT/ardupilot-cov"

for v in v1 v2; do
    src="$REPO/fuzz/mutator/mavlink_mutator.c"
    [[ $v == v1 ]] && src="$REPO/fuzz/variants/mavlink_mutator_v1.c"
    cc -O2 -shared -fPIC -I"$AFLPP_DIR/include" "$src" -o "$BIN/mutator_$v.so"
done
git -C "$AP_FUZZ_ROOT/ardupilot" rev-parse HEAD > "$BIN/ardupilot_commit"
ls -l "$BIN"
