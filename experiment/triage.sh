#!/usr/bin/env bash
#
# CASR triage, pooled across all trials:
#   1. casr-afl turns each trial's crashes into reports (no per-trial clustering),
#      using the same binary that found them.
#   2. Reports are copied into $EXP_ROOT/casr/pooled as <config>__<trial>__<name>,
#      so each keeps the harness and trial that produced it.
#   3. casr-cluster groups the pool by stack trace into $EXP_ROOT/casr/clusters/clN.
#   4. $EXP_ROOT/bugs.tsv gets one row per cluster to fill in after review.
#
# Needs CASR: cargo install casr
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$HERE/configs.sh"
command -v casr-afl >/dev/null || { echo "casr-afl not found (cargo install casr)" >&2; exit 1; }
# Symbolized ASan reports; abort() (panics, state checks) reported with a stack.
export ASAN_OPTIONS="abort_on_error=1:symbolize=1:detect_leaks=0:detect_odr_violation=0:handle_abort=1"
export AP_FUZZ_INSTANCE=41
POOL="$EXP_ROOT/casr/pooled"
CLUSTERS="$EXP_ROOT/casr/clusters"

for dir in "$EXP_ROOT"/trials/*/trial*/; do
    dir=${dir%/}
    c=$(basename "$(dirname "$dir")"); t=$(basename "$dir")
    ls "$dir"/findings/default/crashes/id:* >/dev/null 2>&1 || continue
    if [[ ! -d "$dir/casr" ]]; then
        echo "==> casr-afl $c/$t"
        mkdir -p "$dir/casr-work"
        # Every harness also takes the input as a file path, so @@ works for all.
        # setarch -R: see run_fuzz.sh (clang-14 ASan vs. high ASLR entropy).
        (cd "$dir/casr-work" && setarch -R casr-afl -i "$dir/findings" -o "$dir/casr" --no-cluster \
            -- "$EXP_ROOT/bin/${CFG_BIN[$c]}" @@)
    fi
done

rm -rf "$POOL" "$CLUSTERS"; mkdir -p "$POOL"
for rep in "$EXP_ROOT"/trials/*/trial*/casr/*.casrep; do
    [[ -e "$rep" ]] || continue
    t=$(basename "$(dirname "$(dirname "$rep")")"); c=$(basename "$(dirname "$(dirname "$(dirname "$rep")")")")
    cp "$rep" "$POOL/${c}__${t}__$(basename "$rep")"
done
n=$(find "$POOL" -name '*.casrep' | wc -l)
echo "pooled $n reports"
(( n > 0 )) || exit 0
if (( n == 1 )); then mkdir -p "$CLUSTERS/cl1" && cp "$POOL"/*.casrep "$CLUSTERS/cl1/"
else casr-cluster -c "$POOL" "$CLUSTERS"; fi

# Review template: keep existing verdicts, add new clusters with an empty bug_id.
python3 "$HERE/report.py" --bugs-template
