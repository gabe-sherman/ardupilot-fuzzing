#!/usr/bin/env bash
#
# Fly GUIDED-mode MAV_CMD_NAV_TAKEOFF at each altitude in a release SITL build (no --debug, no ASan,
# so internal errors don't panic, as on a real flight controller), then render the comparison video.
#
#   ./run_flights.sh              # 10, -10 and nan
#   ./run_flights.sh 10 nan       # any subset
#
# Each flight takes ~2.5 minutes (real-time sim). First run also builds SITL (~8 minutes).
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
: "${AP_FUZZ_ROOT:=$HOME/apfuzz}"
: "${OUT:=$AP_FUZZ_ROOT/nan_takeoff_demo}"
PY=$AP_FUZZ_ROOT/venv/bin/python
REL=$AP_FUZZ_ROOT/ardupilot-rel
ALTS=("$@"); (( ${#ALTS[@]} )) || ALTS=(10 -10 nan)

if [[ ! -x $REL/build/sitl/bin/arducopter ]]; then
    # Same ArduPilot checkout as the fuzzer, built as a normal SITL binary.
    rsync -a --exclude=/build "$AP_FUZZ_ROOT/ardupilot/" "$REL/"
    (cd "$REL" && "$PY" ./waf configure --board sitl && "$PY" ./waf copter)
fi

runs=()
for alt in "${ALTS[@]}"; do
    d=$OUT/GUIDED_$alt
    mkdir -p "$d" && cd "$d" && rm -rf logs eeprom.bin
    "$REL/build/sitl/bin/arducopter" --model + --speedup 1 -I0 \
        --defaults "$REL/Tools/autotest/default_params/copter.parm,$HERE/sitl_overrides.parm" > sitl.log 2>&1 &
    sitl=$!
    sleep 3
    timeout 500 "$PY" -I "$HERE/nan_takeoff.py" 5760 GUIDED "$alt" 120 > fly.log 2>&1 || true
    sleep 2; kill "$sitl"; wait "$sitl" 2>/dev/null || true
    grep -E 'ACK|RESULT|could not' fly.log
    runs+=("$d")
done
"$PY" -I "$HERE/render_video.py" "$OUT/nan_takeoff.mp4" 4 "${runs[@]}"
