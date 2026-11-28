# OWON SPE6053 SCPI driver

A small Python driver, command-line interface, and health check for the
**OWON SPE6053** single-channel programmable DC power supply
(0-60 V / 0-5 A / 300 W).

- SCPI over the CH340 USB-serial port, 115200 8N1
- Voltage/current setpoints, OVP/OCP thresholds
- Output control and voltage/current/power readback
- Remote/local control
- No dependencies beyond `pyserial`

The command set is probably shared with other single-output SPE models, but only
the SPE6053 was tested. The firmware quirks in section 4 may be specific to the
tested firmware.

## Files

| File | Purpose |
|---|---|
| [`owon_spe6053.py`](owon_spe6053.py) | driver class and command-line interface |
| [`healthcheck.py`](healthcheck.py) | no-load and optional loaded self-test |

## Requirements

- Python 3.10 or newer
- `pyserial` 3.5 or newer
- A CH340 USB-serial driver. Windows usually installs it automatically; Linux
  uses the in-kernel `ch341` driver.

## Install

```bash
pip install -r requirements.txt
```

## Quick start

```python
from owon_spe6053 import OwonSPE6053

with OwonSPE6053("COM12") as supply:
    supply.remote()
    print(supply.idn())           # OWON,SPE6053,12345678,FV:V5.4.0
    supply.set_voltage(5.0)
    supply.set_current(1.0)       # current limit, not a forced current
    supply.output_on()
    print(supply.measure())       # Measurement(volts=..., amps=..., watts=...)
# Leaving the block turns the output off and returns the unit to local mode.
```

The constructor requires a port; it does not auto-detect. Use `find_port()` or
pass a port explicitly:

```python
from owon_spe6053 import OwonSPE6053, find_port

port = find_port()                 # OWON SPE6053 by *IDN?
with  OwonSPE6053(port) as supply:
    ...
```

`find_port()` scans CH340 ports, queries `*IDN?`, and accepts only
`OWON,SPE6053`. This avoids selecting an OWON OEL1530 or another CH340 device.
Pass the port explicitly if multiple SPE6053 units are attached.

In CV mode the load determines the current. If the load draws more than the
current limit, the supply enters CC and the voltage falls.

## Command line examples

`--port` must come before the subcommand.

```bash
python owon_spe6053.py --port COM12 id
python owon_spe6053.py --port COM12 status
python owon_spe6053.py --port COM12 volt 5.0
python owon_spe6053.py --port COM12 curr 1.0
python owon_spe6053.py --port COM12 ovp 20.0
python owon_spe6053.py --port COM12 ocp 2.0
python owon_spe6053.py --port COM12 load --voltage 5 --current 1 --seconds 3
python owon_spe6053.py --port COM12 off
```

`load` waits 2 seconds for settling, samples, and always turns the output off.

## Health check

```bash
python healthcheck.py --port COM12
python healthcheck.py --port COM12 --load --resistance 11.0 --dmm-voltage 5.0
```

The loaded test expects a resistor across the output, not the OEL1530. Keep the
current limit at 0.2 A or higher and comfortably above the expected load
current. At 5 V and 11 ohm, expected current is about 455 mA; use a 1 A limit.

## 1. Safety and wiring

- Turn the output off before changing wiring.
- Connect the load between the positive and negative output terminals, not
  between positive and chassis GND.
- Set a current limit above the expected load current.
- OVP and OCP cut the output. After a trip, correct the condition and turn the
  output on again.
- `OUTP?` is the only output-state readback; confirm the load is safe before
  enabling.
- The context manager and every CLI command turn the output off on exit.

## 2. Driver API

The class is a thin SCPI wrapper; the CLI and health check are built on it.

| Method | Purpose |
|---|---|
| `idn()` | `*IDN?` |
| `remote()` / `local()` | `SYST:REM` / `SYST:LOC` |
| `set_voltage(v)` / `get_voltage()` | `VOLT` / `VOLT?` |
| `set_current(a)` / `get_current()` | `CURR` / `CURR?` (current limit) |
| `set_voltage_limit(v)` / `get_voltage_limit()` | OVP |
| `set_current_limit(a)` / `get_current_limit()` | OCP |
| `output_on()` / `output_off()` / `output_state()` | `OUTP` / `OUTP?` |
| `measure()` | `Measurement(volts, amps, watts, ovp, ocp, otp, mode)` |
| `measure_voltage()` / `measure_current()` / `measure_power()` | Individual readings |
| `load_constant(v, a, seconds, interval, settle_s)` | Set, enable, sample, always off |

`Measurement.mode_name` maps `0=standby`, `1=CV`, `2=CC`, `3=fault`.

## 3. Verified SCPI map

| Command | Reply / meaning |
|---|---|
| `*IDN?` | `OWON,SPE6053,25520809,FV:V5.4.0` |
| `OUTP ON` / `OUTP OFF` | output on/off |
| `OUTP?` | `ON` / `OFF` on this firmware |
| `VOLT 5.000` / `VOLT?` | 5.000 V setpoint |
| `CURR 1.000` / `CURR?` | 1.000 A current limit |
| `VOLT:LIM 62.000` / `VOLT:LIM?` | OVP threshold |
| `CURR:LIM 5.200` / `CURR:LIM?` | OCP threshold |
| `MEAS:VOLT?` | measured output voltage |
| `MEAS:CURR?` | measured output current |
| `MEAS:POW?` | measured output power |
| `MEAS:ALL?` | `V,I` only on this firmware |
| `MEAS:ALL:INFO?` | `V,I,P,OVP,OCP,OTP,mode` |
| `SYST:REM` / `SYST:LOC` | remote / local |

## 4. Firmware quirks

1. **`OUTP?` returns `ON`/`OFF`**, not `1`/`0` as the manual shows.
2. **`MEAS:ALL?` returns only voltage and current** on V5.4.0. Use
   `MEAS:ALL:INFO?` for power, flags, and mode.
3. **`MEAS:ALL:INFO?` is comma-separated**, not space-separated as in the
   manual.
4. **The output settles slowly.** At a 60 V setpoint, SCPI read 58.8 V after
   1 s, 59.990 V after 2 s, and 60.00 V after about 5 s. The driver waits
   2 seconds by default.
5. **Current readback needs headroom.** Keep the limit at 0.2 A or higher 
   and comfortably above the load current.
6. **OVP/OCP cut the output.** After a protection trip, correct the condition
   and turn the output on again.

## Not tested

- OVP/OCP trip behavior at the thresholds
- Full-current, extended operation
- Memory groups and waveform/curve functions
- LAN interface
