#!/usr/bin/env python3
"""
Drive TWO CubeMars AK-series actuators (AK80-9 + AK10-9) over ONE shared CAN
bus, using the shared-bus mode of AkSeriesActuator (can_ak_seriesmvp.py).

Both motors use the SAME wire protocol (CubeMars manual V3.2.0); they are
distinguished only by their CAN drive ID, so one SocketCAN interface can
carry both.

Usage:
    python3 drive_two_motors.py

Prerequisites (on the Linux/WSL2 host):
    pip3 install python-can
    sudo ip link set can0 type can bitrate 1000000
    sudo ip link set can0 up

Both motors must ALREADY be configured in the CubeMars upper-computer app:
  - unique CAN IDs matching AK80_ID / AK10_ID below
  - CAN bus rate 1 Mbps, periodic feedback enabled
  - motor parameter identification + encoder calibration done
"""

import time

import can

from can_ak_seriesmvp import (
    AkSeriesActuator,
    error_name,
)

# ============================================================================
# CONFIGURATION — adjust to match your CubeMars app setup
# ============================================================================

CHANNEL = "can0"

# Drive IDs MUST match what you set in the CubeMars upper computer.
# They must be different from each other (1..127).
AK80_ID = 0x68   # 104  -> AK80-9
AK10_ID = 0x69   # 105  -> AK10-9

# Mode 6 speed/acceleration limits, in ERPM (electrical rotor RPM).
# Start conservative; raise once you trust the setup.
#   AK80-9: 22 N.m torque actuator — keep it slow for first tests.
AK80_SPEED_ERPM = 1000
AK80_ACCEL_ERPM_S2 = 1000
#   AK10-9: small, light, higher-KV — can go a bit faster.
AK10_SPEED_ERPM = 2000
AK10_ACCEL_ERPM_S2 = 2000

SEND_HZ = 50            # control-loop rate for synchronized motion
TOLERANCE_DEG = 2.0     # arrival tolerance
MOVE_TIMEOUT = 15.0     # per-move timeout (s)


# ============================================================================
# BUS
# ============================================================================

def open_shared_bus():
    """Open ONE SocketCAN bus shared by both motors."""
    try:
        bus = can.Bus(channel=CHANNEL, interface='socketcan', bitrate=1000000)
    except TypeError:
        # Fallback for older python-can versions
        bus = can.Bus(channel=CHANNEL, bustype='socketcan', bitrate=1000000)
    return bus


# ============================================================================
# DEMO PHASES
# ============================================================================

def stream_telemetry(ak80, ak10, duration=3.0):
    """Print feedback from both motors for `duration` seconds (liveness check)."""
    print(f"Streaming telemetry for {duration:.0f} s...")
    end = time.time() + duration
    last_print = 0.0
    saw80 = saw10 = False
    while time.time() < end:
        f80 = ak80.read_feedback(timeout=0.05)
        f10 = ak10.read_feedback(timeout=0.05)
        if f80:
            saw80 = True
        if f10:
            saw10 = True
        if f80 and f10 and time.time() - last_print > 0.5:
            e80 = f" [ERR:{error_name(f80['error'])}]" if f80['error'] else ""
            e10 = f" [ERR:{error_name(f10['error'])}]" if f10['error'] else ""
            print(f"  AK80: {f80['position']:7.1f} deg | {f80['speed']:6.0f} ERPM | "
                  f"{f80['current']:5.2f} A | {f80['temperature']} C{e80}")
            print(f"  AK10: {f10['position']:7.1f} deg | {f10['speed']:6.0f} ERPM | "
                  f"{f10['current']:5.2f} A | {f10['temperature']} C{e10}")
            last_print = time.time()
        time.sleep(0.02)

    ok = True
    if not saw80:
        print("  [WARN] No feedback from AK80-9 (ID 0x%02X) — check ID/wiring/power" % AK80_ID)
        ok = False
    if not saw10:
        print("  [WARN] No feedback from AK10-9 (ID 0x%02X) — check ID/wiring/power" % AK10_ID)
        ok = False
    if ok:
        print("  [OK] Both motors responding.")
    return ok


def synchronized_move(ak80, target80, ak10, target10,
                      send_hz=SEND_HZ, tolerance_deg=TOLERANCE_DEG,
                      timeout=MOVE_TIMEOUT):
    """
    Move BOTH motors to their targets in the SAME control loop.

    Each tick we send one Mode 6 frame to each motor and poll feedback from
    both, so the motion is truly synchronized (a single blocking move_to()
    per motor would serialize the moves instead).
    """
    interval = 1.0 / send_hz
    deadline = time.time() + timeout
    last_print = 0.0
    sent = 0

    while time.time() < deadline:
        tick_start = time.time()
        # 1) Send one command frame to each motor
        ak80.send_position_velocity_frame(target80, AK80_SPEED_ERPM, AK80_ACCEL_ERPM_S2)
        ak10.send_position_velocity_frame(target10, AK10_SPEED_ERPM, AK10_ACCEL_ERPM_S2)
        sent += 1

        # 2) Poll feedback from both
        f80 = ak80.read_feedback(timeout=0.01)
        f10 = ak10.read_feedback(timeout=0.01)

        # 3) Print a status line every 250 ms
        if f80 and f10 and time.time() - last_print > 0.25:
            e80 = f" ERR:{error_name(f80['error'])}" if f80['error'] else ""
            e10 = f" ERR:{error_name(f10['error'])}" if f10['error'] else ""
            print(f"    AK80: {f80['position']:7.1f} deg (target {target80:7.1f}){e80} | "
                  f"AK10: {f10['position']:7.1f} deg (target {target10:7.1f}){e10}")
            last_print = time.time()

        # 4) Done when BOTH are within tolerance
        if f80 and f10 and \
                abs(f80['position'] - target80) <= tolerance_deg and \
                abs(f10['position'] - target10) <= tolerance_deg:
            print(f"    [OK] Both reached target after {sent} frames "
                  f"(AK80={f80['position']:.1f} deg, AK10={f10['position']:.1f} deg)")
            return True

        # Pace to the control rate; never negative if a tick ran long.
        remaining = interval - (time.time() - tick_start)
        if remaining > 0:
            time.sleep(remaining)

    print(f"    [WARN] Timed out after {sent} frames "
          f"(AK80 target {target80:.1f} deg, AK10 target {target10:.1f} deg)")
    return False


def synchronized_position_test(ak80, ak10):
    """A few safe, small synchronized moves to validate the loop."""
    print("=" * 64)
    print(" Synchronized position test (small angles, low speed)")
    print("=" * 64)
    # (ak80_target, ak10_target) — both in degrees from their respective origins
    pairs = [(30.0, 30.0), (0.0, 0.0), (60.0, -30.0), (0.0, 0.0)]
    all_ok = True
    for i, (t80, t10) in enumerate(pairs, 1):
        print(f"\n--- Move {i}/{len(pairs)}: AK80 -> {t80:.1f} deg, "
              f"AK10 -> {t10:.1f} deg ---")
        all_ok &= synchronized_move(ak80, t80, ak10, t10)
        time.sleep(0.5)
    return all_ok


# ============================================================================
# MAIN
# ============================================================================

def main():
    print("=" * 64)
    print(" AK-Series two-motor demo (shared CAN bus)")
    print(f"   AK80-9  @ ID 0x{AK80_ID:02X}   AK10-9 @ ID 0x{AK10_ID:02X}   on {CHANNEL}")
    print("=" * 64)
    print("\nWARNING: the AK80-9 produces up to ~22 N.m of torque.")
    print("         SECURE THE HARDWARE BEFORE POWERING ON.")
    try:
        input("Press Enter to start (or Ctrl+C to abort)...")
    except (KeyboardInterrupt, EOFError):
        print("\nAborted before start.")
        return

    bus = open_shared_bus()
    # Share the ONE bus with both motor objects.
    ak80 = AkSeriesActuator(channel=CHANNEL, drive_id=AK80_ID, bus=bus)
    ak10 = AkSeriesActuator(channel=CHANNEL, drive_id=AK10_ID, bus=bus)

    exit_ok = False
    try:
        print("\n[1/3] Liveness check — streaming telemetry from both motors")
        alive = stream_telemetry(ak80, ak10, duration=3.0)
        if not alive:
            raise RuntimeError(
                "One or both motors did not respond. Verify CAN IDs, wiring "
                "(CAN_H/CAN_L + termination), 1 Mbps bus, and power."
            )

        print("\n[2/3] Setting temporary origins at current position")
        ak80.set_origin(permanent=False)
        ak10.set_origin(permanent=False)
        time.sleep(0.5)

        print("\n[3/3] Synchronized position test")
        exit_ok = synchronized_position_test(ak80, ak10)

        print("\n" + "=" * 64)
        print(" [MVP] Two-motor demo complete!" if exit_ok
              else " [MVP] Demo finished with one or more moves not reaching target.")
        print("=" * 64)

    except KeyboardInterrupt:
        print("\n[STOP] Interrupted by user")
    except Exception as e:
        print(f"\n[ERROR] {e}")
    finally:
        print("Disabling motors and closing bus...")
        for m in (ak80, ak10):
            try:
                m.disable_motor()
            except Exception:
                pass
        bus.shutdown()
        print("[OK] CAN bus closed")


if __name__ == "__main__":
    main()
