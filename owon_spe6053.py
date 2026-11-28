#!/usr/bin/env python3
"""OWON SPE6053 single-channel DC power supply - SCPI driver.

* ``OUTP?`` returns ``ON`` / ``OFF``, not ``1`` / ``0``.
* ``MEAS:ALL?`` returns only voltage and current on this firmware.
* ``MEAS:ALL:INFO?`` is comma-separated and returns
  ``V,I,P,OVP,OCP,OTP,mode``.
* ``VOLT:LIM`` and ``CURR:LIM`` are the OVP and OCP thresholds.
* Current/power readback is accurate with a stable load and headroom. Near the
  current limit, resistor-bank readings were inconsistent; use a stable CC
  load or the DMM there.
* The output and readback settle slowly. Allow about 2 seconds after enabling
  the output or changing voltage; a 60 V setpoint read 59.990 V at 2 s and
  60.00 V at about 5 s.
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass

import serial
from serial.tools import list_ports

__version__ = "1.0.0"
__all__ = ["OwonSPE6053", "Measurement", "OwonError", "find_port"]
BAUD = 115200
MODE_NAMES = {0: "standby", 1: "CV", 2: "CC", 3: "fault"}


class OwonError(RuntimeError):
    """The instrument rejected a command, or the link is not open."""


@dataclass(frozen=True)
class Measurement:
    volts: float
    amps: float
    watts: float
    ovp: str
    ocp: str
    otp: str
    mode: int

    @property
    def mode_name(self) -> str:
        return MODE_NAMES.get(self.mode, f"mode-{self.mode}")


def find_port() -> str | None:
    """Find an OWON SPE6053 by querying CH340 serial ports.

    Other SPE models use different voltage/current ranges. Only a port whose
    ``*IDN?`` reply starts with ``OWON,SPE6053`` is returned; pass an explicit
    port for another model.
    """
    for port in list_ports.comports():
        text = f"{port.device} {port.description} {port.manufacturer or ''}".upper()
        if port.vid != 0x1A86 and "CH340" not in text and "OWON" not in text:
            continue
        try:
            with serial.Serial(port.device, BAUD, timeout=0.6) as link:
                link.reset_input_buffer()
                link.write(b"*IDN?\n")
                time.sleep(0.25)
                reply = link.read_all().decode(errors="replace").strip()
            if reply.upper().startswith("OWON,SPE6053"):
                return port.device
        except Exception:
            continue
    return None


class OwonSPE6053:
    """SCPI driver for the OWON SPE6053."""

    def __init__(self, port: str, baud: int = BAUD, timeout: float = 0.8) -> None:
        self.port = port
        self.baud = baud
        self.timeout = timeout
        self._ser: serial.Serial | None = None

    def open(self) -> "OwonSPE6053":
        self._ser = serial.Serial(
            self.port, self.baud, timeout=self.timeout, write_timeout=1.0
        )
        time.sleep(0.2)
        self._ser.reset_input_buffer()
        return self

    def close(self) -> None:
        if self._ser is not None and self._ser.is_open:
            self._ser.close()
        self._ser = None

    def __enter__(self) -> "OwonSPE6053":
        return self.open()

    def __exit__(self, *_exc: object) -> None:
        try:
            if self._ser is not None and self._ser.is_open:
                try:
                    self.output_off()
                except Exception:
                    pass
                try:
                    self.local()
                except Exception:
                    pass
        finally:
            self.close()

    @property
    def ser(self) -> serial.Serial:
        if self._ser is None or not self._ser.is_open:
            raise OwonError("serial port is not open")
        return self._ser

    def query(self, cmd: str, wait: float = 0.15) -> str:
        """Send one command or query and return the reply."""
        self.ser.reset_input_buffer()
        self.ser.write((cmd + "\n").encode())
        time.sleep(wait)
        reply = self.ser.read_all().decode(errors="replace").strip()
        if reply.upper().startswith("ERR"):
            raise OwonError(f"{cmd}: {reply}")
        return reply

    def write(self, cmd: str) -> str:
        return self.query(cmd)

    def idn(self) -> str:
        return self.query("*IDN?")

    def remote(self) -> None:
        self.write("SYST:REM")

    def local(self) -> None:
        self.write("SYST:LOC")

    def set_voltage(self, volts: float) -> float:
        self.write(f"VOLT {volts:.3f}")
        return self.get_voltage()

    def get_voltage(self) -> float:
        return float(self.query("VOLT?"))

    def set_current(self, amps: float) -> float:
        self.write(f"CURR {amps:.3f}")
        return self.get_current()

    def get_current(self) -> float:
        return float(self.query("CURR?"))

    def set_voltage_limit(self, volts: float) -> float:
        self.write(f"VOLT:LIM {volts:.3f}")
        return self.get_voltage_limit()

    def get_voltage_limit(self) -> float:
        return float(self.query("VOLT:LIM?"))

    def set_current_limit(self, amps: float) -> float:
        self.write(f"CURR:LIM {amps:.3f}")
        return self.get_current_limit()

    def get_current_limit(self) -> float:
        return float(self.query("CURR:LIM?"))

    def output_on(self) -> None:
        self.write("OUTP ON")
        if self.output_state() != "ON":
            raise OwonError("output did not turn on")

    def output_off(self) -> None:
        self.write("OUTP OFF")

    def output_state(self) -> str:
        reply = self.query("OUTP?").upper()
        if reply in {"ON", "1"}:
            return "ON"
        if reply in {"OFF", "0"}:
            return "OFF"
        return reply

    def measure(self) -> Measurement:
        raw = self.query("MEAS:ALL:INFO?")
        parts = [part.strip() for part in raw.replace(",", " ").split()]
        if len(parts) >= 7:
            return Measurement(
                volts=float(parts[0]),
                amps=float(parts[1]),
                watts=float(parts[2]),
                ovp=parts[3],
                ocp=parts[4],
                otp=parts[5],
                mode=int(float(parts[6])),
            )
        return Measurement(
            volts=self.measure_voltage(),
            amps=self.measure_current(),
            watts=self.measure_power(),
            ovp="OFF",
            ocp="OFF",
            otp="OFF",
            mode=0,
        )

    def measure_voltage(self) -> float:
        return float(self.query("MEAS:VOLT?"))

    def measure_current(self) -> float:
        return float(self.query("MEAS:CURR?"))

    def measure_power(self) -> float:
        return float(self.query("MEAS:POW?"))

    def load_constant(
        self,
        volts: float,
        amps: float,
        seconds: float,
        interval: float = 0.5,
        settle_s: float = 2.0,
    ) -> list[Measurement]:
        """Set a voltage and current limit, enable the output, and sample."""
        self.set_voltage(volts)
        self.set_current(amps)
        out: list[Measurement] = []
        self.output_on()
        try:
            if settle_s > 0:
                time.sleep(settle_s)
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                time.sleep(interval)
                out.append(self.measure())
        finally:
            self.output_off()
        return out


def _fmt(meas: Measurement) -> str:
    return (
        f"{meas.volts:7.3f} V  {meas.amps:7.3f} A  {meas.watts:7.3f} W  "
        f"{meas.mode_name:<8} OVP={meas.ovp} OCP={meas.ocp} OTP={meas.otp}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="OWON SPE6053 SCPI driver and CLI")
    parser.add_argument("--port", default=None, help="serial port (default: auto-detect)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("id")
    sub.add_parser("status")
    sub.add_parser("measure")
    sub.add_parser("off")
    sub.add_parser("local")

    for name in ("volt", "curr", "ovp", "ocp"):
        p = sub.add_parser(name)
        p.add_argument("value", type=float)

    p = sub.add_parser("load")
    p.add_argument("--voltage", type=float, default=5.0)
    p.add_argument("--current", type=float, default=1.0)
    p.add_argument("--seconds", type=float, default=3.0)
    p.add_argument("--interval", type=float, default=0.5)
    p.add_argument("--settle", type=float, default=2.0)

    args = parser.parse_args()
    port = args.port or find_port()
    if not port:
        parser.error("no OWON SPE supply found; pass --port COMx")

    with OwonSPE6053(port) as supply:
        supply.remote()
        try:
            if args.cmd == "id":
                print(supply.idn())

            elif args.cmd == "status":
                print(supply.idn())
                print("output    ", supply.output_state())
                print("voltage   ", f"{supply.get_voltage():.3f} V")
                print("current   ", f"{supply.get_current():.3f} A")
                print("OVP       ", f"{supply.get_voltage_limit():.3f} V")
                print("OCP       ", f"{supply.get_current_limit():.3f} A")
                print("measure   ", _fmt(supply.measure()))

            elif args.cmd == "measure":
                print(_fmt(supply.measure()))

            elif args.cmd == "volt":
                print("voltage:", f"{supply.set_voltage(args.value):.3f} V")

            elif args.cmd == "curr":
                print("current:", f"{supply.set_current(args.value):.3f} A")

            elif args.cmd == "ovp":
                print("OVP:", f"{supply.set_voltage_limit(args.value):.3f} V")

            elif args.cmd == "ocp":
                print("OCP:", f"{supply.set_current_limit(args.value):.3f} A")

            elif args.cmd == "load":
                if args.current < 0.2:
                    print(
                        "WARNING: current limit below 0.2 A; current readback "
                        "may be inaccurate. Use 0.2 A or higher."
                    )
                for meas in supply.load_constant(
                    args.voltage,
                    args.current,
                    args.seconds,
                    args.interval,
                    args.settle,
                ):
                    print(_fmt(meas))

            elif args.cmd == "off":
                supply.output_off()
                print("output:", supply.output_state())

            elif args.cmd == "local":
                pass
        finally:
            try:
                supply.output_off()
            except Exception:
                pass
            try:
                supply.local()
            except Exception:
                pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
