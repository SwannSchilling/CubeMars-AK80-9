# CubeMars AK80-9 V3.0 Python Control

Simple, clean Python control for CubeMars AK80-9 actuators using raw CAN bus communication. No broken dependencies, no outdated libraries — just direct CAN protocol implementation based on the official CubeMars documentation.

## What This Is

A lightweight Python wrapper around `python-can` that implements the CubeMars CAN protocol. All servo mode commands are supported:
- Position control (with and without speed limits)
- Velocity control
- Current/Torque control
- Duty cycle control
- Real-time feedback (position, velocity, current, temperature, errors)

**Why not use existing libraries?**
- Most are 4+ years old and unmaintained
- Complex dependency chains that break on modern systems
- This implementation: ~150 lines, zero external dependencies beyond `python-can`

## Hardware Requirements

- **Motor:** CubeMars AK80-9 V3.0 KV100 (or similar AK series)
- **CAN Interface:** Any SocketCAN-compatible adapter:
  - FYSETC UCAN (recommended — native `gs_usb` driver)
  - PEAK PCAN-USB
  - Kvaser CAN adapters
  - Any MCP2515-based module (requires `slcan`)
- **Power Supply:** 48V DC, capable of supplying peak current (motor draws up to ~10A under load)
- **Platform:** Linux (Raspberry Pi, Ubuntu, etc.) or Windows with WSL2

## Pre-Flight Setup

### Linux (Raspberry Pi / Ubuntu)

#### 1. Install CAN utilities

```bash
sudo apt update
sudo apt install can-utils python3-pip -y
pip3 install python-can
```

#### 2. Connect hardware

- **CAN wiring:**
  - Motor Blue wire → CAN_H on adapter
  - Motor White wire → CAN_L on adapter
  - Ground connection recommended for noise immunity
- **Power:** Connect 48V to motor's red (+) and black (-) wires
- **USB:** Plug CAN adapter into your computer

#### 3. Identify your CAN device

```bash
# Check if adapter is detected
lsusb

# Find the serial port (for SLCAN devices)
ls /dev/tty*
# Look for /dev/ttyACM0 or /dev/ttyUSB0

# Check for native CAN device (gs_usb)
ip link show
# May already show can0 or can1
```

#### 4. Bring up CAN interface

**Option A: Native gs_usb driver (FYSETC UCAN, modern adapters)**

```bash
# Set bitrate and bring up
sudo ip link set can0 type can bitrate 1000000
sudo ip link set can0 up

# Verify it's running
ip link show can0
# Should show: state UP
```

**Option B: SLCAN driver (older USB-CAN adapters)**

```bash
# Create SLCAN interface
sudo slcand -o -c -s8 /dev/ttyACM0 can0

# Bring it up
sudo ip link set can0 up

# Verify
ip link show can0
```

#### 5. Test CAN communication

```bash
# Monitor CAN traffic (leave this running)
candump can0

# In another terminal, you should see motor feedback streaming
# If motor is powered, you'll see messages like:
# can0  00002968  [8]  XX XX XX XX XX XX XX XX
```

#### 6. Make CAN interface persistent (optional)

Create systemd service to auto-start on boot:

```bash
sudo nano /etc/systemd/system/can0.service
```

Paste this (adjust for your adapter type):

```ini
[Unit]
Description=CAN Interface Setup
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/sbin/ip link set can0 type can bitrate 1000000
ExecStartPost=/sbin/ip link set can0 up
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
```

Enable it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable can0.service
sudo systemctl start can0.service
```

### Windows

**Windows native support is limited.** Recommended approach:

#### Option 1: WSL2 (Windows Subsystem for Linux) — Recommended

1. Install WSL2: `wsl --install` in PowerShell
2. Install Ubuntu from Microsoft Store
3. Install usbipd to forward USB devices:

```powershell
   # In PowerShell (Admin)
   winget install usbipd
   
   # List devices
   usbipd list
   
   # Bind your CAN adapter (note the busid)
   usbipd bind --busid X-X
   
   # Attach to WSL
   usbipd attach --wsl --busid X-X
```

4. In WSL Ubuntu terminal, follow Linux setup instructions above

#### Option 2: Native Windows with python-can

```bash
pip install python-can

# May require specific drivers for your CAN adapter
# Check manufacturer documentation
```

**Note:** `candump` and `cansend` tools are not available natively on Windows. Use WSL2 for full compatibility.

### macOS

Limited support. Best option is to use a virtual machine running Linux or use python-can with compatible hardware drivers.

## Troubleshooting

### "RTNETLINK answers: Invalid argument"

```bash
# Interface was misconfigured. Reset it:
sudo pkill slcand
sudo ip link delete can0
# Then retry setup steps
```

### "No buffer space available"

CAN transmit queue is full. Usually caused by:

1. Previous Python script still running: `pkill -9 python3`
2. Too many commands sent too fast

Reset the interface:

```bash
sudo ip link set can0 down
sudo ip link set can0 up
```

### "Permission denied" on /dev/ttyACM0

```bash
# Add your user to dialout group
sudo usermod -a -G dialout $USER
# Log out and back in
```

### No motor response in candump

1. **Check power:** Motor LED should be lit
2. **Check CAN wiring:** Try swapping CAN_H and CAN_L
3. **Check termination:** 120Ω resistors needed at both ends of CAN bus
4. **Check bitrate:** Must be 1 Mbps (1000000)
5. **Check motor ID:** Make sure you're sending to correct ID

View CAN errors:

```bash
candump can0 -e  # Shows error frames
```

### Motor spins too fast / uncontrollably

Use `set_position_speed()` instead of `set_position()`:

```python
# BAD - no speed limit
motor.set_position(180)

# GOOD - speed limited
motor.set_position_speed(180, speed_rpm=2000, accel_rpm=2000)
```

## Motor Configuration

Before using this code, configure your motor using the CubeMars upper computer software:

1. **Download** the upper computer from [CubeMars Technical Support](https://www.cubemars.com/technical-support-and-software-download.html)
2. **Connect** motor via RUBIK LINK V3.0 (USB-serial adapter)
3. **Set CAN ID** (default is 1, this code uses 0x68/104 — adjust as needed)
4. **Set CAN bitrate** to 1 Mbps
5. **Choose control mode:** Servo or MIT (this code uses Servo mode)
6. **Calibrate** motor and encoder (required on first setup)

## CubeMars CAN Protocol Overview

### Message Format

All messages use **extended 29-bit CAN IDs**:

```
CAN_ID = motor_id | (packet_type << 8)
```

**Example:** Motor ID 0x68, Position command (type 4)

```
CAN_ID = 0x68 | (0x04 << 8) = 0x468
```

### Servo Mode Commands (TX to Motor)

| Packet Type | Command         | Data Format                              | Description                   |
|-------------|-----------------|------------------------------------------|-------------------------------|
| 0           | Duty Cycle      | `int32` duty * 100000                    | PWM duty cycle control        |
| 1           | Current         | `int32` current * 1000                   | Current control (mA)          |
| 2           | Brake Current   | `int32` current * 1000                   | Brake with current            |
| 3           | RPM             | `int32` rpm                              | Velocity control              |
| 4           | Position        | `int32` position * 10000                 | Position control (degrees)    |
| 5           | Set Origin      | `uint8` mode                             | Zero current position         |
| 6           | Position + Speed| `int32` pos, `int16` speed, `int16` accel| Position with limits          |
| 8           | MIT Mode        | See MIT protocol                         | Impedance control             |

### Servo Mode Feedback (RX from Motor)

**CAN ID:** `0x2900 + motor_id`

**Data bytes (8 total):**

| Bytes     | Field        | Scaling               | Example                  |
|-----------|--------------|-----------------------|--------------------------|
| [0-1]     | Position     | × 0.1 → degrees       | 0x0640 = 1600 → 160.0°   |
| [2-3]     | Velocity     | × 10 → RPM            | 0x0000 = 0 → 0 RPM       |
| [4-5]     | Current      | × 0.01 → Amps         | 0x0000 = 0 → 0.0 A       |
| [6]       | Temperature  | °C                    | 0x14 = 20°C              |
| [7]       | Error code   | 0 = no error          | 0x00 = No error          |

**Example decoding:**

```
Raw: 06 40 00 00 00 00 14 00

Position: 0x0640 = 1600  → 1600 * 0.1 = 160.0°
Speed:    0x0000 = 0     → 0 * 10   = 0 RPM
Current:  0x0000 = 0     → 0 * 0.01 = 0.0 A
Temp:     0x14   = 20    → 20°C
Error:    0x00   = 0     → No error
```

### Important: Continuous Commands Required

The motor does **NOT** remember target positions. You must send position commands repeatedly (typically 20-50 Hz) until the motor reaches the target. This is a safety feature — if communication is lost, the motor stops rather than continuing to an old target.

## Testing with Raw CAN Commands

Before using Python, verify communication with terminal commands:

### Find Your Motor ID

Your motor was configured with a CAN ID during calibration. Common values:

- `0x01` (1 decimal) — common default
- `0x68` (104 decimal) — used in examples below

Check your motor's configuration or try scanning:

```bash
# Try different IDs (example for ID 1-10)
for id in $(seq 1 10); do
  printf "Testing ID %d (0x%02X)...\n" $id $id
  cansend can0 $(printf "%03X" $id)#8000000000000000
  sleep 0.2
done

# Watch candump for responses
```

### Position Control (No Speed Limit)

```bash
# Move to 90 degrees
# CAN_ID = 0x68 | (0x04 << 8) = 0x468
# Position: 90° * 10000 = 900000 = 0x000DBBA0
cansend can0 00000468#000DBBA000000000

# Move to 180 degrees
# Position: 180° * 10000 = 1800000 = 0x001B7740
cansend can0 00000468#001B774000000000

# Move to 0 degrees
cansend can0 00000468#0000000000000000
```

⚠️ **Note:** Single commands won't complete the motion. Motor needs repeated commands:

```bash
# Move to 180° (send 50 times at 20Hz)
for i in {1..50}; do
  cansend can0 00000468#001B774000000000
  sleep 0.05
done
```

### Position Control WITH Speed Limit (Recommended)

```bash
# Move to 180° at 2000 RPM max
# CAN_ID = 0x68 | (0x06 << 8) = 0x668
# Position: 180° * 10000 = 0x001B7740
# Speed: 2000 RPM / 10 = 200 = 0x00C8
# Accel: 2000 RPM / 10 = 200 = 0x00C8
for i in {1..50}; do
  cansend can0 00000668#001B774000C800C8
  sleep 0.05
done

# Move back to 0° at 2000 RPM
for i in {1..50}; do
  cansend can0 00000668#0000000000C800C8
  sleep 0.05
done
```

### Velocity Control

```bash
# Spin at 1000 RPM
# CAN_ID = 0x68 | (0x03 << 8) = 0x368
# RPM: 1000 = 0x03E8
for i in {1..50}; do
  cansend can0 00000368#000003E800000000
  sleep 0.05
done

# Stop
for i in {1..20}; do
  cansend can0 00000368#0000000000000000
  sleep 0.05
done
```

### Current Control

```bash
# Apply 2.0 Amps
# CAN_ID = 0x68 | (0x01 << 8) = 0x168
# Current: 2.0 A * 1000 = 2000 = 0x07D0
for i in {1..50}; do
  cansend can0 00000168#000007D000000000
  sleep 0.05
done
```

### Monitor Feedback

```bash
# Watch all CAN traffic
candump can0

# Filter only your motor (ID 0x68)
candump can0,2968:1FFF

# Log to file
candump -l can0
```

## Python Usage

### Basic Example

```python
from cubemars_control import AK80_9_Motor
import time

# Create motor controller (adjust motor_id to match your motor)
motor = AK80_9_Motor(motor_id=0x68)

# Read current state
motor.update()
print(f"Position: {motor.position:.1f}°")
print(f"Velocity: {motor.velocity:.0f} RPM")
print(f"Current: {motor.current:.2f} A")
print(f"Temperature: {motor.temperature}°C")

# Move to 90 degrees with speed limit
for i in range(50):  # Send for ~2.5 seconds
    motor.set_position_speed(90, speed_rpm=2000, accel_rpm=2000)
    motor.update()
    motor.print_status()
    time.sleep(0.05)

# Stop and cleanup
motor.stop()
motor.close()
```

### Advanced Control Loop

```python
from cubemars_control import AK80_9_Motor
import time

motor = AK80_9_Motor(motor_id=0x68)

# Define a trajectory (sine wave)
import math

print("Running smooth sine wave trajectory...")
for t in range(200):
    # Calculate target position (sine wave between 0-180°)
    target_pos = 90 + 90 * math.sin(t * 0.1)

    # Send position command
    motor.set_position_speed(target_pos, speed_rpm=3000, accel_rpm=3000)

    # Read feedback
    motor.update()

    # Print status every 10 iterations
    if t % 10 == 0:
        motor.print_status()

    time.sleep(0.02)  # 50Hz control loop

motor.close()
```

### Multi-Motor Control (e.g. AK80-9 + AK10-9)

Both motors use the same CAN protocol and can be driven from one host over a
single SocketCAN interface — each motor is addressed by its own CAN drive ID.

**Prerequisites:**
- Each motor configured in the CubeMars upper-computer app with a **unique CAN ID**
  (examples below: AK80-9 = `0x68`/104, AK10-9 = `0x69`/105), 1 Mbps, periodic feedback.
- Both motors on the same CAN bus (CAN_H/CAN_L, 120 Ω termination at each end).
- The AK80-9 and AK10-9 have very different torque/speed envelopes — use
  different, conservative speed limits per motor.

**Quick start (demo script):**

```bash
python3 drive_two_motors.py
```

Streams telemetry from both motors, sets temporary origins, then runs a
synchronized small-angle position test. Edit the IDs and speed limits at the
top of the script to match your setup.

**Using the shared bus in your own code:**

```python
import can
from can_ak_seriesmvp import AkSeriesActuator
import time

# ONE bus, two motors
bus = can.Bus(channel="can0", interface="socketcan", bitrate=1000000)
ak80 = AkSeriesActuator(channel="can0", drive_id=0x68, bus=bus)  # AK80-9
ak10 = AkSeriesActuator(channel="can0", drive_id=0x69, bus=bus)  # AK10-9

# Synchronized ~50 Hz control loop
while True:
    ak80.send_position_velocity_frame(target80_deg, 1000, 1000)  # ERPM
    ak10.send_position_velocity_frame(target10_deg, 2000, 2000)  # ERPM
    fb80 = ak80.read_feedback(timeout=0.01)
    fb10 = ak10.read_feedback(timeout=0.01)
    if fb80 and fb10 and reached(fb80, fb10):
        break
    time.sleep(0.01)

bus.shutdown()
```

Notes:
- `read_feedback()` matches frames by arbitration ID, so it is safe when both
  motors stream on the shared bus (no per-call filter clobbering).
- `close()` only shuts the bus down when that instance opened it itself.
- For multi-turn positions beyond ±3200°, enable the optional 4-byte position
  feedback frame (control mode 16, param `0x8000`) and decode `0x2Axx`.

> **Status of the older scripts:** `can_CubeMars.py`, `canCubeMarsArduino.py`,
> `can_driver.py` and `can_test.py` are earlier single-motor drafts, kept for
> reference only. New work should use `can_ak_seriesmvp.py` + `drive_two_motors.py`.

## API Reference

### `AK80_9_Motor(motor_id, can_channel='can0')`

Initialize motor controller.

**Parameters:**

| Parameter     | Type   | Default | Description                          |
|---------------|--------|---------|--------------------------------------|
| `motor_id`    | `int`  | —       | Motor CAN ID (0x01-0x7F)             |
| `can_channel` | `str`  | `'can0'`| CAN interface name                   |

**Attributes:**

| Attribute     | Type   | Description                           |
|---------------|--------|---------------------------------------|
| `position`    | `float`| Current position in degrees           |
| `velocity`    | `float`| Current velocity in RPM               |
| `current`     | `float`| Current draw in Amps                  |
| `temperature` | `int`   | Motor temperature in Celsius          |
| `error`       | `int`   | Error code (0 = no error)             |

### Methods

#### `update() -> bool`

Read motor feedback. Call this frequently (20-50 Hz) to get latest state.

**Returns:** `True` if feedback received, `False` otherwise

#### `set_position(position_deg: float)`

Set target position without speed limiting.

⚠️ **Warning:** Motor will move at maximum speed. Use `set_position_speed()` for controlled motion.

#### `set_position_speed(position_deg: float, speed_rpm: int = 2000, accel_rpm: int = 2000)`

Set target position with speed and acceleration limits. **Recommended for safe operation.**

**Parameters:**

| Parameter       | Type   | Default | Description              |
|-----------------|--------|---------|--------------------------|
| `position_deg`  | `float`| —       | Target position (degrees)|
| `speed_rpm`     | `int`  | `2000`  | Maximum speed (RPM)      |
| `accel_rpm`     | `int`  | `2000`  | Maximum acceleration     |

#### `set_rpm(rpm: int)`

Set target velocity in RPM.

#### `set_current(current_amps: float)`

Set target current in Amps (torque control).

#### `set_duty_cycle(duty: float)`

Set PWM duty cycle (-1.0 to 1.0).

#### `set_brake_current(current_amps: float)`

Apply braking current.

#### `set_origin()`

Zero the motor at current position.

#### `stop()`

Stop motor (set velocity to 0).

#### `print_status()`

Print formatted status line with all state variables.

#### `close()`

Cleanup and close CAN bus connection.

## Safety Notes

⚠️ **IMPORTANT SAFETY WARNINGS:**

1. **Secure the motor** before testing — 22 Nm of torque can cause injury
2. **Start with low speeds** (500-1000 RPM) for testing
3. **Use `set_position_speed()`** instead of `set_position()` to limit velocity
4. **Emergency stop:** Power off 48V supply or `Ctrl+C` Python script
5. **Check temperature:** Motor will report over-temp errors if driven too hard
6. **Proper wiring:** Double-check CAN_H/CAN_L and power connections
7. **Continuous operation:** Don't send commands >10Hz without feedback monitoring

## Performance Characteristics

| Metric              | Value              |
|---------------------|--------------------|
| Communication freq  | 20-50 Hz typical   |
| Max frequency       | ~800 Hz            |
| Position resolution | 0.1 degrees        |
| Velocity resolution | 0.1 RPM            |
| Current resolution  | 0.01 Amps          |
| CAN bitrate         | 1 Mbps (fixed)     |
| Latency             | ~2-5 ms typical    |

## License

MIT License — feel free to use in your projects!

## Contributing

Pull requests welcome! Please test on real hardware before submitting.

## Acknowledgments

- Based on CubeMars official Arduino library
- Protocol documentation from CubeMars
- Inspired by TMotorCANControl and mini-cheetah-tmotor-python-can projects

## Support

- **CubeMars Official:** [www.cubemars.com](https://www.cubemars.com)
- **CubeMars Documentation:** [Technical Support](https://www.cubemars.com/technical-support-and-software-download.html)
- **Issues:** Please open a GitHub issue with:
  - Hardware setup (motor model, CAN adapter)
  - OS and Python version
  - Output of `candump can0` and error messages

---

**Built with ❤️ for the robotics community**