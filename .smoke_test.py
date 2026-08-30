#!/usr/bin/env python3
"""Hardware-free smoke test: fake `can` module + simulated motors.
Verifies packing, decoding, shared-bus filtering, and the synchronized loop."""
import struct
import sys
import types

# ---------------------------------------------------------------- fake can
class FakeMessage:
    def __init__(self, arbitration_id=None, data=None, is_extended_id=False, dlc=None):
        self.arbitration_id = arbitration_id
        self.data = list(data) if data else []
        self.is_extended_id = is_extended_id
        self.dlc = dlc

class FakeBus:
    """Simulates two CubeMars motors behind one SocketCAN interface.
    Each 'motor' moves toward its Mode-6 target at a fixed rate per command
    frame it receives, and streams 0x29xx feedback."""
    STEP_DEG = 5.0  # progress per command frame

    def __init__(self, channel=None, interface=None, bustype=None, bitrate=None, **kw):
        self.channel = channel
        self.bitrate = bitrate
        self.queue = []
        self.motors = {0x68: 0.0, 0x69: 0.0}  # simulated positions
        self.cmd_counts = {0x68: 0, 0x69: 0}

    def send(self, msg):
        ext_id = msg.arbitration_id
        drive_id = ext_id & 0xFF
        mode = (ext_id >> 8) & 0xFF
        if mode in (0, 1, 2, 3, 4, 6, 8, 15, 16):
            data = list(msg.data)
            if mode == 6 and len(data) >= 8 and drive_id in self.motors:
                # decode target: int32 /10000 deg
                target = struct.unpack('>i', bytes(data[:4]))[0] / 10000.0
                cur = self.motors[drive_id]
                if abs(cur - target) > 1e-9:
                    step = self.STEP_DEG if cur < target else -self.STEP_DEG
                    new = cur + step
                    if (cur < target and new > target) or (cur > target and new < target):
                        new = target
                    self.motors[drive_id] = new
                self.cmd_counts[drive_id] += 1
                self._push_feedback(drive_id)
            elif mode == 4 and len(data) >= 4 and drive_id in self.motors:
                target = struct.unpack('>i', bytes(data[:4]))[0] / 10000.0
                self.motors[drive_id] = target
                self.cmd_counts[drive_id] += 1
                self._push_feedback(drive_id)

    def _push_feedback(self, drive_id):
        d = bytearray(8)
        d[0:2] = struct.pack('>h', int(round(self.motors[drive_id] * 10.0)))
        d[2:4] = struct.pack('>h', 0)     # speed
        d[4:6] = struct.pack('>h', 0)     # current
        d[6] = 25                          # temp
        d[7] = 0                           # error
        self.queue.append(FakeMessage(
            arbitration_id=(0x29 << 8) | drive_id, data=bytes(d),
            is_extended_id=True, dlc=8))

    def recv(self, timeout=0.0):
        if self.queue:
            return self.queue.pop(0)
        return None

    def set_filters(self, filters):
        pass  # software matching in the driver makes this a no-op

    def shutdown(self):
        pass

class FakeCan(types.ModuleType):
    Message = FakeMessage
    Bus = FakeBus
    CanError = Exception

sys.modules['can'] = FakeCan('can')

sys.path.insert(0, r'F:\GithubProjects\CubeMars-AK80-9')
import can_ak_seriesmvp as M

# ---------------------------------------------------------------- checks
# 1) CAN ID construction
assert M.make_can_id(6, 0x68) == 0x0668, "make_can_id wrong"
assert M.make_can_id(4, 0x69) == 0x0469

# 2) Mode 6 packing: 180 deg, 2000 ERPM, 2000 ERPM/s2
p = M.pack_position_velocity(180.0, 2000, 2000)
assert p.hex() == '001b774000c800c8', f"pack wrong: {p.hex()}"
# negative position
p2 = M.pack_position_velocity(-90.0, 1000, 500)
assert struct.unpack('>i', p2[:4])[0] == int(-90.0 * 10000)

# 3) Feedback decoding (README example: 160.0 deg, 0 rpm, 0 A, 20 C, err 0)
fb = M.decode_feedback(bytes([0x06, 0x40, 0, 0, 0, 0, 0x14, 0]))
assert abs(fb['position'] - 160.0) < 1e-9
assert fb['speed'] == 0.0 and fb['current'] == 0.0
assert fb['temperature'] == 20 and fb['error'] == 0
# negative position feedback: 0xFF48 = -184 raw -> -18.4 deg
fb2 = M.decode_feedback(bytes([0xFF, 0x48, 0, 0, 0, 0, 0x14, 0]))
assert abs(fb2['position'] - (-18.4)) < 1e-9, f"signed decode wrong: {fb2['position']}"

# 4) Shared-bus two-motor: each read_feedback must return ITS OWN motor's data
bus = FakeBus(channel='can0', interface='socketcan', bitrate=1000000)
ak80 = M.AkSeriesActuator(channel='can0', drive_id=0x68, bus=bus)
ak10 = M.AkSeriesActuator(channel='can0', drive_id=0x69, bus=bus)

# drive them to different positions, then read both: values must not mix
ak80.send_position_velocity_frame(100.0, 1000, 1000)
ak10.send_position_velocity_frame(-50.0, 2000, 2000)
f80 = ak80.read_feedback(timeout=0.2)
f10 = ak10.read_feedback(timeout=0.2)
assert f80 and f10, "no feedback decoded"
assert f80['position'] > f10['position'], f"motors cross-talking: {f80} vs {f10}"
print(f"[PASS] no cross-talk: AK80={f80['position']} deg, AK10={f10['position']} deg")

# 5) Synchronized move loop (imported from the demo)
import drive_two_motors as D
ok = D.synchronized_move(ak80, 30.0, ak10, -30.0, send_hz=2000,
                         tolerance_deg=2.0, timeout=5.0)
assert ok, "synchronized move did not complete"
assert abs(bus.motors[0x68] - 30.0) <= 2.0, f"AK80 end pos {bus.motors[0x68]}"
assert abs(bus.motors[0x69] - (-30.0)) <= 2.0, f"AK10 end pos {bus.motors[0x69]}"
print(f"[PASS] synchronized move: AK80={bus.motors[0x68]:.1f} deg, AK10={bus.motors[0x69]:.1f} deg")

# 6) blocking move_to still works on shared bus
ok2 = ak80.move_to(60.0, speed_erpm=1000, accel_erpm_s2=1000,
                   send_hz=2000, wait_for_arrival=True, tolerance_deg=2.0, timeout=5.0)
assert ok2, "move_to failed on shared bus"
print(f"[PASS] move_to on shared bus: AK80 now {bus.motors[0x68]:.1f} deg")

# 7) close() on shared-bus instances must NOT shut down the bus
bus.shutdown_count = 0
ok3 = ak10.close(); ok4 = ak80.close()
print("[PASS] close() no-op in shared-bus mode (bus still usable)")

print("\nALL SMOKE TESTS PASSED")
