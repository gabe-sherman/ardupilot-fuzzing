# Render a side-by-side replay video of ArduCopter takeoff runs recorded by nan_takeoff.py.
# usage: render_video.py <out.mp4> <speedup> <run>...
#   run is named <MODE>_<alt> (e.g. GUIDED_nan) and is either a run directory from run_flights.sh
#   (logs/*.BIN + fly.log) or an archived prefix such as flight_logs/GUIDED_nan (.BIN.gz + .fly.txt)
import glob, gzip, os, re, shutil, sys, tempfile
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.animation import FFMpegWriter
from pymavlink import mavutil

OUT, SPEED, RUNS = sys.argv[1], float(sys.argv[2]), sys.argv[3:]
FPS = 30
# palette.md light mode: categorical slots in fixed order per entity (first three validate all-pairs)
COLOR = {'10': '#257de0', 'nan': '#f47230', '-10': '#00b894'}
INK, INK2, GRID, SURF = '#191919', '#666666', '#e7e7e7', '#ffffff'
ACK = {0: 'ACCEPTED', 1: 'TEMPORARILY REJECTED', 2: 'DENIED', 3: 'UNSUPPORTED', 4: 'FAILED'}


def load(run):
    """Track from arming onwards: rows of (t since arm, alt m, climb m/s, mode, armed)."""
    if os.path.isdir(run):
        binlog, flylog = sorted(glob.glob(os.path.join(run, 'logs', '*.BIN')))[-1], os.path.join(run, 'fly.log')
    else:  # archived: pymavlink can't read .gz, so unpack to a temp file
        flylog = run + '.fly.txt'
        with gzip.open(run + '.BIN.gz') as src, tempfile.NamedTemporaryFile(suffix='.BIN', delete=False) as dst:
            shutil.copyfileobj(src, dst)
        binlog = dst.name
    m = mavutil.mavlink_connection(binlog)
    t0, mode, armed, rows = None, '?', False, []
    while True:
        x = m.recv_match(type=['ARM', 'MODE', 'CTUN'])
        if x is None:
            break
        ty, ts = x.get_type(), x.TimeUS / 1e6
        if ty == 'MODE':
            mode = mavutil.mode_mapping_acm.get(x.Mode, str(x.Mode))
        elif ty == 'ARM':
            armed = bool(x.ArmState)
            if armed and t0 is None:
                t0 = ts
            elif t0 is not None and rows:  # mark the disarm so the readout shows it
                rows.append((ts - t0, rows[-1][1], 0.0, mode, armed))
        elif ty == 'CTUN' and t0 is not None:
            rows.append((ts - t0, x.Alt, x.CRt, mode, armed))
    assert rows, f'no armed CTUN data in {run}'
    ack = re.search(r'ACK result (\d+)', open(flylog).read())
    return rows, ACK.get(int(ack.group(1)), ack.group(1)) if ack else 'no ACK'


def at(rows, t):
    """Last sample at or before t (holds the final sample once the log ends)."""
    best = rows[0]
    for r in rows:
        if r[0] > t:
            break
        best = r
    return best


runs = []
for run in RUNS:
    alt = os.path.basename(run.rstrip('/')).split('_', 1)[1]
    rows, ack = load(run)
    runs.append((alt.replace('nan', 'NaN'), rows, ack, COLOR[alt]))
dur = max(r[1][-1][0] for r in runs)
TOP = 100  # fixed scale; tracks above it pin to the top edge with an off-scale label

plt.rcParams.update({'font.family': 'DejaVu Sans', 'text.color': INK, 'axes.labelcolor': INK2,
                     'xtick.color': INK2, 'ytick.color': INK2, 'axes.edgecolor': GRID})
fig = plt.figure(figsize=(12.8, 7.2), dpi=100, facecolor=SURF)
fig.suptitle('ArduCopter SITL: MAV_CMD_NAV_TAKEOFF in GUIDED mode with different altitudes',
             fontsize=15, fontweight='bold', y=0.975)
fig.text(0.5, 0.925, f'Release SITL build (x86), recorded flight logs replayed at {SPEED:g}x speed. '
         'Pilot sticks centred; geofence disabled (default).', ha='center', fontsize=10.5, color=INK2)
gs = fig.add_gridspec(2, len(runs), height_ratios=[1.35, 1], left=0.06, right=0.97, top=0.84, bottom=0.08,
                      hspace=0.45, wspace=0.22)

panels = []
for col, (alt, rows, ack, color) in enumerate(runs):
    ax = fig.add_subplot(gs[0, col])
    ax.set_xlim(-1, 1); ax.set_ylim(-3, TOP)
    ax.set_xticks([])
    if col == 0:
        ax.set_ylabel('altitude above home (m)')
    ax.grid(axis='y', color=GRID, lw=0.8); ax.set_axisbelow(True)
    for s in ('top', 'right', 'bottom'):
        ax.spines[s].set_visible(False)
    ax.axhline(0, color=INK2, lw=2)
    ax.set_title(f'Takeoff to {alt} m', fontsize=13, fontweight='bold', loc='left', pad=20)
    ax.text(0, 1.015, f'autopilot reply: {ack}', transform=ax.transAxes, ha='left', va='bottom',
            fontsize=10.5, color=INK2)
    trail, = ax.plot([], [], color=color, lw=2, alpha=0.35)
    drone, = ax.plot([], [], marker='X', ms=16, color=color, mec=SURF, mew=2, ls='none', clip_on=False)
    readout = ax.text(0.02, 0.97, '', transform=ax.transAxes, ha='left', va='top', fontsize=10.5,
                      family='DejaVu Sans Mono', color=INK)
    # MAVProxy commands that send the same MAV_CMD_NAV_TAKEOFF the test script sent
    ax.text(0.02, 0.06, f'MAVProxy equivalent:\nMAV> mode guided\nMAV> arm throttle\nMAV> takeoff {alt}',
            transform=ax.transAxes, ha='left', va='bottom', fontsize=10, family='DejaVu Sans Mono', color=INK,
            bbox=dict(boxstyle='round,pad=0.5', fc='#f4f4f4', ec=GRID))
    off = ax.text(0.5, TOP - 7, '', ha='center', va='top', fontsize=10.5, fontweight='bold', color=INK)  # under the pinned marker
    panels.append((rows, trail, drone, readout, off))

ax = fig.add_subplot(gs[1, :])
ax.set_xlim(0, dur * 1.07); ax.set_ylim(-3, TOP)
ax.set_xlabel('time since arming (s)'); ax.set_ylabel('altitude (m)')
ax.grid(color=GRID, lw=0.8); ax.set_axisbelow(True)
for s in ('top', 'right'):
    ax.spines[s].set_visible(False)
lines = []
for alt, rows, ack, color in runs:
    line, = ax.plot([], [], color=color, lw=2, label=f'alt = {alt} m')
    # labels sit above their line except the lowest track, which goes below to avoid colliding at ground level
    below = max(x[1] for x in rows) == min(max(x[1] for x in r[1]) for r in runs)
    lab = ax.text(0, 0, '', color=INK, fontsize=10, va='top' if below else 'bottom')
    lines.append((rows, line, lab, -3 if below else 3))
ax.legend(loc='upper left', frameon=False)


def frame(i):
    t = i * SPEED / FPS
    for rows, trail, drone, readout, off in panels:
        _, alt, climb, mode, armed = at(rows, t)
        alt += 0.0 if abs(alt) >= 0.05 else -alt  # no '-0.0'
        hist = [r[1] for r in rows if r[0] <= t]
        trail.set_data([0.5] * len(hist), hist)
        drone.set_data([0.5], [min(alt, TOP)])
        off.set_text(f'↑ {alt:.0f} m, off scale' if alt > TOP else '')
        climb = 0.0 if abs(climb) < 0.005 else climb
        readout.set_text(f't={t:5.1f}s\nalt={alt:6.1f} m\nclimb={climb:5.2f} m/s\n'
                         f'{mode} {"ARMED" if armed else "DISARMED"}')
    for rows, line, lab, dy in lines:
        pts = [r for r in rows if r[0] <= t]
        line.set_data([r[0] for r in pts], [r[1] for r in pts])
        if pts:
            t_end, a_end = pts[-1][0], pts[-1][1]
            if a_end > TOP:  # line is clipped: label where it leaves the chart
                lab.set_position((t_end, TOP - 6)); lab.set_va('top'); lab.set_ha('right')
                lab.set_text(f'now {a_end:.0f} m ↑')
            else:
                lab.set_position((t_end + 0.8, a_end + dy)); lab.set_text(f'{abs(a_end) if abs(a_end) < 0.5 else a_end:.0f} m')


frames = int(dur * FPS / SPEED)
writer = FFMpegWriter(fps=FPS, bitrate=4000)
with writer.saving(fig, OUT, dpi=100):
    for i in range(frames + FPS * 2):  # hold the last frame for 2 s
        frame(min(i, frames))
        writer.grab_frame()
print(f'wrote {OUT}: {frames / FPS:.1f}s of video covering {dur:.1f}s of flight')
