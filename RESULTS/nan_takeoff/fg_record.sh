#!/usr/bin/env bash
#
# Record a 3D FlightGear video of GUIDED-mode MAV_CMD_NAV_TAKEOFF at each altitude.
# Needs: sudo apt install flightgear xvfb, and the release SITL build from run_flights.sh.
#
#   ./fg_record.sh                # 10, -10 and nan  -> $OUT/nan_takeoff_3d.mp4
#   REC=90 ./fg_record.sh nan     # longer recording of one case
#
# FlightGear runs inside its own Xvfb display, so nothing opens on the desktop.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
: "${AP_FUZZ_ROOT:=$HOME/apfuzz}"
: "${OUT:=$AP_FUZZ_ROOT/fg_demo}"
: "${REC:=60}"        # seconds recorded per flight, from the takeoff command on
: "${SPEED:=3}"       # playback speed-up in the joined video
PY=$AP_FUZZ_ROOT/venv/bin/python
REL=$AP_FUZZ_ROOT/ardupilot-rel
DISP=:99
MONO=/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf
# FlightGear's runway spot at BIKF (Keflavik): its bundled scenery covers only Iceland and Hawaii.
HOME_LOC=63.98504421,-22.59248365,46.6,270
ALTS=("$@"); (( ${#ALTS[@]} )) || ALTS=(10 -10 nan)
[[ -x $REL/build/sitl/bin/arducopter ]] || { echo "build SITL first: ./run_flights.sh" >&2; exit 1; }
mkdir -p "$OUT"

# The arducopter model's on-screen /apm/* readout is never filled by the external FDM (always 0):
# use a copy of the aircraft without it.
if [[ ! -d $OUT/aircraft ]]; then
    cp -r "$REL/Tools/autotest/aircraft" "$OUT/aircraft"
    python3 - "$OUT/aircraft/arducopter/arducopter-set.xml" <<'EOF'
import re, sys
p = sys.argv[1]; s = open(p).read()
s, n = re.subn(r'\s*<script>.*?</script>', '', s, flags=re.S)
assert n == 1, 'expected one <script> block'
open(p, 'w').write(s)
EOF
fi

pids=()
cleanup() { (( ${#pids[@]} )) && kill "${pids[@]}" 2>/dev/null; pkill -f "fgfs --native-fdm=socket,in,10,,5503" 2>/dev/null || true; }
trap cleanup EXIT

Xvfb $DISP -screen 0 1280x720x24 > "$OUT/xvfb.log" 2>&1 & pids+=($!)
sleep 2
# dbus-run-session: fgfs aborts on a D-Bus assertion when there is no session bus (WSL, headless).
DISPLAY=$DISP dbus-run-session -- fgfs --native-fdm=socket,in,10,,5503,udp --fdm=external \
    --aircraft=arducopter --fg-aircraft="$OUT/aircraft" --airport=BIKF --geometry=1280x720 \
    --start-date-gmt=2026:06:21:13:00:00 --disable-sound --disable-fullscreen --disable-random-objects \
    --disable-ai-models --wind=0@0 --disable-hud --telnet=5401 \
    --prop:/sim/menubar/visibility=false > "$OUT/fg.log" 2>&1 & pids+=($!)
until "$PY" -I "$HERE/fg_props.py" get /sim/current-view/name >/dev/null 2>&1; do sleep 2; done
sleep 20   # scenery and model finish loading after the props server is up
# Helicopter View looks down at the drone from a fixed distance: the runway shrinking below shows the climb.
"$PY" -I "$HERE/fg_props.py" set /sim/current-view/view-number 1 /sim/current-view/field-of-view 20

clips=()
for alt in "${ALTS[@]}"; do
    d=$OUT/GUIDED_$alt
    mkdir -p "$d" && cd "$d" && rm -rf logs eeprom.bin alt.txt caption.txt
    printf 'MAV> takeoff %s' "$alt" > caption.txt; : > alt.txt
    "$REL/build/sitl/bin/arducopter" --model + --speedup 1 -I0 --enable-fgview --home=$HOME_LOC \
        --defaults "$REL/Tools/autotest/default_params/copter.parm,$HERE/sitl_overrides.parm" > sitl.log 2>&1 &
    sitl=$!
    sleep 3
    ALT_FILE=$d/alt.txt "$PY" -I "$HERE/nan_takeoff.py" 5760 GUIDED "$alt" $((REC + 5)) > fly.log 2>&1 &
    fly=$!
    until grep -q "sending NAV_TAKEOFF" fly.log; do sleep 0.5; kill -0 $fly 2>/dev/null || { cat fly.log; exit 1; }; done
    for _ in $(seq 20); do grep -q "ACK result" fly.log && break; sleep 0.25; done
    case $(grep -o 'ACK result [0-9]*' fly.log | awk '{print $3}') in
        0) reply=ACCEPTED ;; 2) reply=DENIED ;; 4) reply=FAILED ;; '') reply='no reply' ;; *) reply=other ;;
    esac
    printf 'MAV> mode guided / arm throttle\nMAV> takeoff %s\nautopilot reply: %s' "$alt" "$reply" > caption.txt
    box="fontfile=$MONO:fontsize=26:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=12:line_spacing=6"
    ffmpeg -loglevel error -y -f x11grab -framerate 30 -video_size 1280x720 -i $DISP -t "$REC" \
        -vf "drawtext=$box:textfile=caption.txt:x=24:y=24,drawtext=$box:textfile=alt.txt:reload=1:x=24:y=h-th-36" \
        -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p clip.mp4
    wait $fly || true; kill $sitl 2>/dev/null; wait $sitl 2>/dev/null || true
    grep -E 'ACK|RESULT' fly.log
    clips+=("$d/clip.mp4")
done

# One sped-up file per takeoff (nan_takeoff_3d_<alt>.mp4), then all of them joined.
: > "$OUT/concat.txt"
for i in "${!clips[@]}"; do
    f=$OUT/nan_takeoff_3d_${ALTS[$i]}.mp4
    ffmpeg -loglevel error -y -i "${clips[$i]}" -vf "setpts=PTS/$SPEED,drawtext=fontfile=$MONO:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=8:text='${SPEED}x speed':x=w-tw-24:y=24" \
        -c:v libx264 -preset slow -crf 20 -pix_fmt yuv420p "$f"
    echo "file '$f'" >> "$OUT/concat.txt"
    echo "wrote $f"
done
# Same encoder settings for every part, so the join is a stream copy.
ffmpeg -loglevel error -y -f concat -safe 0 -i "$OUT/concat.txt" -c copy "$OUT/nan_takeoff_3d.mp4"
echo "wrote $OUT/nan_takeoff_3d.mp4"
