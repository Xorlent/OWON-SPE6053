#!/usr/bin/env python3
"""Health check for an OWON SPE6053.

Without --load, only setpoint, protection, and communication checks are run.
With --load, the output is enabled into a known resistor and the voltage and
current readback are compared with the setpoint and optional DMM voltage.

The supply's current readback can read high near the current limit. Keep the
limit comfortably above the expected load current, or use --dmm-voltage.
"""

from __future__ import annotations

import argparse
import sys
import time

from owon_spe6053 import OwonSPE6053, find_port

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name:<34} {detail}")


def no_load_checks(supply: OwonSPE6053) -> None:
    print("== identity ==")
    idn = supply.idn()
    check("IDN", idn.upper().startswith("OWON,SPE"), idn)
    check("output off", supply.output_state() == "OFF", supply.output_state())

    print("\n== setpoint round-trip ==")
    for value in (0.1, 1.0, 5.0, 12.0, 30.0, 60.0):
        got = supply.set_voltage(value)
        check(f"VOLT {value:g}", abs(got - value) <= 0.011, f"readback {got:g}")

    for value in (0.01, 0.1, 1.0, 5.0):
        got = supply.set_current(value)
        check(f"CURR {value:g}", abs(got - value) <= 0.011, f"readback {got:g}")

    print("\n== protection round-trip ==")
    for value in (12.0, 30.0, 60.0, 62.0):
        got = supply.set_voltage_limit(value)
        check(f"VOLT:LIM {value:g}", abs(got - value) <= 0.011, f"readback {got:g}")
    for value in (0.1, 1.0, 5.0, 5.2):
        got = supply.set_current_limit(value)
        check(f"CURR:LIM {value:g}", abs(got - value) <= 0.011, f"readback {got:g}")

    print("\n== remote/local ==")
    supply.local()
    supply.remote()
    check("local -> remote", supply.idn().upper().startswith("OWON,SPE"))

    supply.set_voltage(5.0)
    supply.set_current(2.0)
    supply.set_voltage_limit(62.0)
    supply.set_current_limit(5.2)
    supply.output_off()
    check("restored output off", supply.output_state() == "OFF")


def load_checks(
    supply: OwonSPE6053,
    resistance: float,
    voltage: float,
    current_limit: float,
    seconds: float,
    dmm_voltage: float | None,
) -> None:
    print("\n== loaded test ==")
    expected_ma = (dmm_voltage or voltage) / resistance * 1000.0
    if current_limit < 0.2:
        print(
            "  WARNING: current limit below 0.2 A; current readback may be "
            "inaccurate. Use 0.2 A or higher."
        )
    supply.set_voltage(voltage)
    supply.set_current(current_limit)
    supply.output_on()
    try:
        time.sleep(max(2.0, min(seconds, 5.0)))
        meas = supply.measure()
    finally:
        supply.output_off()

    actual_ma = meas.amps * 1000.0
    error = (actual_ma - expected_ma) / expected_ma * 100.0
    print(f"  expected: {expected_ma:.3f} mA at {resistance:.4f} ohm")
    print(f"  measured: {actual_ma:.3f} mA, {meas.volts:.3f} V, {meas.watts:.3f} W")
    print(f"  error: {error:+.2f}%  mode: {meas.mode_name}")

    check("output off after load", supply.output_state() == "OFF")
    check(
        "voltage readback",
        abs(meas.volts - voltage) <= max(0.05, 0.03 * voltage),
        f"{meas.volts:.3f} V",
    )
    if dmm_voltage is not None:
        check(
            "current vs DMM",
            abs(error) <= 5.0,
            f"{error:+.2f}%",
        )
    if actual_ma > 0.8 * current_limit * 1000.0:
        print(
            "  WARNING: load is close to the current limit; current readback "
            "may be high. Use a larger limit or the DMM."
        )

    supply.output_off()
    supply.set_voltage(5.0)
    supply.set_current(2.0)
    supply.set_voltage_limit(62.0)
    supply.set_current_limit(5.2)


def main() -> int:
    parser = argparse.ArgumentParser(description="OWON SPE6053 health check")
    parser.add_argument("--port", default=None, help="serial port (default: auto-detect)")
    parser.add_argument("--load", action="store_true", help="run a loaded test")
    parser.add_argument("--resistance", type=float, default=11.0, help="load resistance")
    parser.add_argument("--voltage", type=float, default=5.0, help="output voltage")
    parser.add_argument(
        "--current-limit",
        type=float,
        default=1.0,
        help="current limit; keep well above expected load current",
    )
    parser.add_argument("--seconds", type=float, default=1.0)
    parser.add_argument("--dmm-voltage", type=float, default=None)
    args = parser.parse_args()

    port = args.port or find_port()
    if not port:
        print("No OWON SPE supply found; pass --port COMx", file=sys.stderr)
        return 1

    print(f"port {port}")
    try:
        with OwonSPE6053(port) as supply:
            supply.remote()
            no_load_checks(supply)
            if args.load:
                load_checks(
                    supply,
                    args.resistance,
                    args.voltage,
                    args.current_limit,
                    args.seconds,
                    args.dmm_voltage,
                )
            supply.output_off()
            supply.local()
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 1

    failed = [row for row in RESULTS if not row[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    for name, _, detail in failed:
        print(f"  FAILED: {name} {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
