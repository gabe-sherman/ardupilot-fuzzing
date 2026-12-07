# Fly SITL copter: arm in MODE, send MAV_CMD_NAV_TAKEOFF with ALT (nan or a number), log telemetry for DURATION s.
# usage: nan_takeoff.py <port> <mode_name> <alt> [duration=60]
import os, sys, time, math
from pymavlink import mavutil
port, mode, alt = int(sys.argv[1]), sys.argv[2].upper(), float(sys.argv[3])
DUR = float(sys.argv[4]) if len(sys.argv) > 4 else 60
m = mavutil.mavlink_connection(f'tcp:127.0.0.1:{port}', source_system=255)
m.wait_heartbeat(timeout=60)
m.mav.request_data_stream_send(m.target_system, m.target_component, mavutil.mavlink.MAV_DATA_STREAM_ALL, 10, 1)

THR = [1000]  # throttle low to arm, then centred after the takeoff command (pilot not touching the sticks)
def rc():
    m.mav.rc_channels_override_send(m.target_system, m.target_component, 1500, 1500, THR[0], 1500, 0, 0, 0, 0)

def drain(t, show=True):
    end = time.time() + t
    while time.time() < end:
        rc()
        msg = m.recv_match(blocking=True, timeout=0.2)
        if msg and msg.get_type() == 'STATUSTEXT' and show:
            print('  STATUSTEXT:', msg.text, flush=True)

# wait until the EKF/GPS let us arm
for attempt in range(60):
    drain(2, show=False)
    if m.flightmode != mode:  # GPS modes are refused until the EKF has a position
        m.set_mode(m.mode_mapping()[mode])
        continue
    m.arducopter_arm()
    drain(1, show=False)
    if m.motors_armed():
        break
else:
    sys.exit('could not arm')
print(f'armed in {mode}; sending NAV_TAKEOFF alt={alt}', flush=True)
m.mav.command_long_send(m.target_system, m.target_component, mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
                        0, 0, 0, 0, 0, 0, 0, alt)
THR[0] = 1500

t0 = time.time(); last = 0; maxalt = -1e9; maxpwm = 0; pwm = None
while time.time() - t0 < DUR:
    rc()
    msg = m.recv_match(blocking=True, timeout=0.2)
    if not msg:
        continue
    ty = msg.get_type()
    if ty == 'COMMAND_ACK' and msg.command == mavutil.mavlink.MAV_CMD_NAV_TAKEOFF:
        print('  ACK result', msg.result, flush=True)
    elif ty == 'STATUSTEXT':
        print('  STATUSTEXT:', msg.text, flush=True)
    elif ty == 'SERVO_OUTPUT_RAW':
        maxpwm = max(maxpwm, msg.servo1_raw, msg.servo2_raw, msg.servo3_raw, msg.servo4_raw)
        pwm = (msg.servo1_raw, msg.servo2_raw, msg.servo3_raw, msg.servo4_raw)
    elif ty == 'GLOBAL_POSITION_INT':
        a = msg.relative_alt / 1000; vz = -msg.vz / 100; maxalt = max(maxalt, a)
        if os.environ.get('ALT_FILE'):  # live readout for fg_record.sh (ffmpeg drawtext reloads it each frame)
            with open(os.environ['ALT_FILE'] + '.tmp', 'w') as f:
                f.write(f't+{time.time() - t0:5.1f}s   altitude {a:6.1f} m   climb {vz:4.1f} m/s')
            os.replace(os.environ['ALT_FILE'] + '.tmp', os.environ['ALT_FILE'])  # atomic, so no half-written frames
        if time.time() - last > 3:
            last = time.time()
            print(f'  t={time.time()-t0:4.1f}s alt={a:7.2f}m climb={vz:6.2f}m/s mode={m.flightmode} armed={m.motors_armed()} pwm={pwm}', flush=True)
print(f'RESULT mode={mode} alt_cmd={alt} max_alt={maxalt:.2f}m max_pwm={maxpwm} final_mode={m.flightmode} armed={m.motors_armed()}')
