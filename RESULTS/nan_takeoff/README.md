# NaN altitude in MAV_CMD_NAV_TAKEOFF

The one finding from the 12-trial fuzzing run (`../report.txt`) that has an effect outside SITL.

## The bug

`MAV_CMD_NAV_TAKEOFF` with altitude (param7) = NaN is accepted by ArduCopter. The only
sanity check on the altitude is "can't take off downwards" (`ArduCopter/takeoff.cpp`):

```cpp
if (takeoff_alt_m <= copter.current_loc.alt * 0.01) {   // false for NaN, so NaN passes
    return false;
}
```

What happens next depends on the flight mode:

- **GUIDED** (the usual mode for a GCS-commanded takeoff): `Location::set_alt_m(NaN)` converts
  `NaN * 100` to `int32_t` (`AP_Common/Location.h`). That conversion is undefined behaviour: x86
  gives `INT_MIN`, and the takeoff target becomes a garbage altitude far above the vehicle.
- **Loiter, AltHold, PosHold, Sport, ZigZag, FlowHold**: the NaN goes straight into the
  takeoff target, and on to the position controller (`AP_InternalError::constraining_nan`, 0x400).

Suggested fix: reject non-finite altitudes in `GCS_MAVLINK_Copter::handle_MAV_CMD_NAV_TAKEOFF`:

```cpp
if (!isfinite(packet.z)) {
    return MAV_RESULT_DENIED;
}
```

## Evidence

`nan_takeoff.mp4` is a replay of three recorded flights in a release SITL build (x86, no `--debug`,
no ASan, `SIM_FLOAT_EXCEPT 0`), with GUIDED mode, sticks centred and the default (disabled) geofence:

| takeoff altitude | autopilot reply | result after 120 s |
|---|---|---|
| 10 | ACCEPTED | climbs to 10 m and holds |
| -10 | FAILED | stays on the ground |
| NaN | **ACCEPTED** | **climbing at the 2.5 m/s limit, 296 m and still going** |

On x86 builds the climb only ends when something else intervenes: a pilot mode change, an
altitude fence, a battery failsafe or a new GCS command. ARM flight controllers (STM32, Pi-based
Linux boards) convert NaN to 0 instead, so on them the GUIDED case most likely becomes a harmless
takeoff to 0 m. **That has not been tested.** On every build the command is accepted when it
should be rejected. Loiter and ZigZag did not leave the ground in this setup, even for a normal
10 m takeoff, so their airborne behaviour with a NaN target is untested.

Anyone who can send MAVLink to an armed copter on the ground can trigger this. MAVLink signing is
off by default. A GCS that sends NaN for an empty altitude field would trigger it too.

In MAVProxy, the same sequence would be (not run here; MAVProxy wasn't installed):

```
MAV> mode guided
MAV> arm throttle
MAV> takeoff nan
```

## Files

- `nan_takeoff.mp4`: the comparison video (altitude replay from the flight logs).
- `nan_takeoff_3d.mp4`: the same three takeoffs filmed live in FlightGear (3x speed), with each
  takeoff also saved on its own as `nan_takeoff_3d_10.mp4`, `nan_takeoff_3d_-10.mp4` and
  `nan_takeoff_3d_nan.mp4` (20 s each). The caption
  shows the command and the autopilot's real reply, and the bottom readout is live telemetry. The
  flights are at BIKF (Keflavik) because FlightGear's bundled scenery covers only Iceland and Hawaii.
  `fg_record.sh` re-records it (needs `sudo apt install flightgear xvfb`; about 7 minutes) and
  `fg_props.py` sets FlightGear's camera over its telnet props server.
- `flight_logs/GUIDED_<alt>.BIN.gz`: ArduPilot dataflash logs of the three flights. Open them in
  UAV Log Viewer or Mission Planner (gunzip first) and plot `CTUN.Alt`.
  `GUIDED_<alt>.fly.txt` is the test script's console output, with the COMMAND_ACK.
- `run_flights.sh`: builds the release SITL binary (first run only), flies each altitude and
  renders the video. `./run_flights.sh` flies 10, -10 and nan. About 2.5 minutes per flight.
- `nan_takeoff.py`: arms in a mode, sends the takeoff and logs telemetry (pymavlink, TCP 5760).
- `render_video.py`: renders the video from run directories or from the archived logs:
  `render_video.py out.mp4 4 flight_logs/GUIDED_10 flight_logs/GUIDED_-10 flight_logs/GUIDED_nan`
- `sitl_overrides.parm`: turns off SITL's float traps, as on flight hardware.
- `decode_input.py`: decodes a fuzzer input (README "Input format") into MAVLink messages.
- `../../fuzz/pocs/nav_takeoff_nan.bin`: the fuzzer's original crashing input
  (`stdin/trial1 id:000042`): HEARTBEAT, set mode ZigZag, arm, NAV_TAKEOFF with param7 = NaN.
  It panics the fuzz harness with `AP_InternalError::error_t::constraining_nan`.

## The other fuzzing crashes

All 520 crashing inputs were replayed against the binary that found them. 366 reproduced and 154
did not (120 exited cleanly and 34 timed out, mostly from the low-stability persistent config). No
run produced an AddressSanitizer report. The reproduced crashes come down to four root causes:

| root cause | inputs | real-world? |
|---|---|---|
| `Location` (0,0,0) panic, from `SET_POSITION_TARGET_GLOBAL_INT` or a mission guided item | 230 | weak: the panic is SITL-only; flight firmware flies to lat/lon/alt (0,0,0) if an untrusted GCS can send it |
| `SERIAL_CONTROL` "stream is nullptr" | 127 | no: the panic is SITL-only, and hardware returns |
| simulated I2C devices (TOFSenseF, MCP9600, MaxSonar) via `DEVICE_OP_READ` | 8 | no: the simulator's sensor models abort |
| NaN takeoff altitude (this page) | 1 | yes |
