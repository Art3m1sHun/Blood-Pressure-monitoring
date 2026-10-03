#!/usr/bin/env python3
"""Small CLI to remote-control an already-running GUI.

The GUI (bpmon_gui/app.py) stays exactly as it is -- open it as usual with
`./blood_pressure`. This script does not launch or replace it; it just sends
it commands from another terminal (over SSH, say), the same way
`./blood_pressure --stop` already does for stopping.

Usage:
    python3 bpmon_ctl.py start [--port 1234] [--sim]
                                [--calib SBP/DBP]
                                [--age N] [--height CM] [--weight KG]
                                [--gender Male|Female|Other]
                                [--model-mode PPG-ECG|PPG]
    python3 bpmon_ctl.py stop
    python3 bpmon_ctl.py status

"start" and "stop" require a GUI to already be running (found via the same
.bp_gui.pid file `./blood_pressure --stop` uses); "status" is read-only and
works whether or not a GUI is up.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bpmon_gui.core import (  # noqa: E402
    ACCURACY_NOTICE,
    GUI_PID_FILE,
    MODEL_DIRS,
    current_session_max_sample_id,
    fetch_estimates,
    latest_bp_estimate_id,
    parse_calibration,
    parse_patient_info,
    parse_port,
    write_control_command,
)


def _running_gui_pid() -> int | None:
    """The PID a live GUI wrote to GUI_PID_FILE, or None if none is running."""

    if not GUI_PID_FILE.exists():
        return None

    try:
        pid = int(GUI_PID_FILE.read_text().strip())
    except (OSError, ValueError):
        return None

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        # Exists, just owned by someone else -- still "running" for our purposes.
        pass

    return pid


def _require_running_gui() -> int:
    pid = _running_gui_pid()
    if pid is None:
        print(
            "No running GUI found. Open it first with ./blood_pressure, "
            "then run this command again.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return pid


def cmd_start(args: argparse.Namespace) -> int:
    _require_running_gui()

    # Validate locally first, with the exact same rules the GUI itself would
    # apply -- fail fast here instead of silently queuing a bad command.
    try:
        parse_port(args.port)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    sbp_text, dbp_text = ("", "")
    if args.calib:
        try:
            sbp_text, dbp_text = args.calib.split("/", 1)
        except ValueError:
            print("Error: --calib must look like SBP/DBP, e.g. 118/76.", file=sys.stderr)
            return 1

    try:
        parse_calibration(sbp_text, dbp_text)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    # parse_patient_info never raises -- blank/bad fields just become None --
    # but calling it here still catches a badly-formed --age/--height/--weight
    # early, with the same message field-by-field the GUI would show.
    parse_patient_info(args.age or "", args.height or "", args.weight or "", args.gender or "")

    if args.model_mode is not None and args.model_mode not in MODEL_DIRS:
        print(
            f"Error: --model-mode must be one of {', '.join(MODEL_DIRS)}.",
            file=sys.stderr,
        )
        return 1

    command = {"action": "start", "port": args.port, "sim": args.sim}
    if args.calib:
        command["calib_sbp"] = sbp_text
        command["calib_dbp"] = dbp_text
    if args.age is not None:
        command["age"] = args.age
    if args.height is not None:
        command["height"] = args.height
    if args.weight is not None:
        command["weight"] = args.weight
    if args.gender is not None:
        command["gender"] = args.gender
    if args.model_mode is not None:
        command["model_mode"] = args.model_mode

    write_control_command(command)
    print("Start command sent. Check the GUI window for confirmation.")
    return 0


def cmd_stop(_args: argparse.Namespace) -> int:
    pid = _require_running_gui()
    os.kill(pid, signal.SIGUSR1)
    print(f"Sent stop-and-export request to the running GUI (pid {pid}).")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    gui_pid = _running_gui_pid()
    print(f"GUI running: {'yes (pid ' + str(gui_pid) + ')' if gui_pid else 'no'}")
    print(f"Samples recorded this session: {current_session_max_sample_id()}")

    latest_id = latest_bp_estimate_id()
    estimates = fetch_estimates(latest_id - 1) if latest_id else []
    if not estimates:
        print("No blood-pressure estimate yet.")
        return 0

    estimate = estimates[-1]
    print(
        f"Latest estimate ({estimate.timestamp}): "
        f"SBP {estimate.sbp:.1f} / DBP {estimate.dbp:.1f} mmHg [{estimate.status}]"
    )
    for warning in estimate.warnings():
        print(f"  ! {warning}")
    print(ACCURACY_NOTICE)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Remote-control an already-running blood-pressure GUI."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    start_parser = subparsers.add_parser("start", help="Start acquisition on the running GUI.")
    start_parser.add_argument("--port", default="1234")
    start_parser.add_argument("--sim", action="store_true", help="Use the simulated sensor.")
    start_parser.add_argument("--calib", metavar="SBP/DBP", default=None)
    start_parser.add_argument("--age", default=None)
    start_parser.add_argument("--height", default=None)
    start_parser.add_argument("--weight", default=None)
    start_parser.add_argument("--gender", default=None)
    start_parser.add_argument("--model-mode", dest="model_mode", default=None)
    start_parser.set_defaults(func=cmd_start)

    stop_parser = subparsers.add_parser("stop", help="Stop acquisition and export (same as ./blood_pressure --stop).")
    stop_parser.set_defaults(func=cmd_stop)

    status_parser = subparsers.add_parser("status", help="Show the latest estimate (read-only).")
    status_parser.set_defaults(func=cmd_status)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
