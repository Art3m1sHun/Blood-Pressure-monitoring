#!/usr/bin/env python3
"""./blood_pressure --serial from end to end, with a pseudo-terminal as the ESP32.

Two clean PPG signals arrive and a cuff reading is given.  Both signals must be recorded and no
window may get SBP/DBP.  The model's own quality check does not ensure that: it takes the second
PPG for an ECG (see test_bp_model), so the launcher has to say that there is none.

The signals go in ten times faster than real time.  The gateway counts samples, so it cuts the
same windows as it would live.

Usage: test_serial_mode.py <repo_root>, with the interpreter that has the model's libraries
"""
import functools
import glob
import importlib.util
import math
import operator
import os
import pty
import random
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.abspath(sys.argv[1])
FS, SPEEDUP, ANSWERS = 125, 10, 3
CHECKS, FAILURES = [0], []


def check(cond, what):
    CHECKS[0] += 1
    if not cond:
        FAILURES.append(what)
        print(f"FAIL: {what}")


def text(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def ppg(seq, delay, rng):
    phase = (seq * 1.25 / FS) % 1.0
    return (math.exp(-((phase - 0.36 - delay) / 0.1) ** 2)
            + 0.3 * math.exp(-((phase - 0.61 - delay) / 0.1) ** 2) + rng.gauss(0.0, 0.01))


def frame(seq, rng):
    body = "%d,%.5f,%.5f" % (seq % 65536, 0.8 * ppg(seq, 0.0, rng), ppg(seq, 0.04, rng))
    return "$%s*%02X\n" % (body, functools.reduce(operator.xor, body.encode()))


def answers(work):
    """What the model said about each window, from the gateway's log."""
    return [line.split("BP estimate", 1)[1] for line in text(os.path.join(work, "gateway.log")).splitlines()
            if "BP estimate" in line]


def feed(esp32, work, launcher, deadline):
    rng, seq, start = random.Random(1), 0, time.monotonic()
    pending = b"ets Jun  8 2016 00:22:57\n#BOOT\n"
    while len(answers(work)) < ANSWERS and launcher.poll() is None and time.monotonic() < deadline:
        while seq < (time.monotonic() - start) * FS * SPEEDUP:
            pending += frame(seq, rng).encode()
            seq += 1
        try:
            pending = pending[os.write(esp32, pending[:2048]):]
        except BlockingIOError:
            pass                # the bridge has not caught up yet
        time.sleep(0.01)


def main():
    if any(importlib.util.find_spec(name) is None for name in ("numpy", "scipy", "onnxruntime")):
        print("SKIP: this interpreter lacks the model's libraries")
        return 0

    with tempfile.TemporaryDirectory() as work:
        # The launcher works in its own folder, so a copy keeps the recording out of the repo.
        shutil.copy(os.path.join(REPO_ROOT, "blood_pressure"), work)
        for name in ("bin", "tools", "model_ai", "scripts"):
            os.symlink(os.path.join(REPO_ROOT, name), os.path.join(work, name))
        os.mkdir(os.path.join(work, "sessions"))

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        esp32, bridge_end = pty.openpty()
        os.set_blocking(esp32, False)
        env = {k: v for k, v in os.environ.items() if not k.startswith("BP_")}
        env["BP_PYTHON"] = sys.executable
        out = os.path.join(work, "out.txt")

        with open(out, "w") as f:
            launcher = subprocess.Popen(
                ["bash", "./blood_pressure", "--serial", os.ttyname(bridge_end), "--calib", "118/76",
                 "--port", str(port), "--no-oled"],
                cwd=work, env=env, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 60
            while "serial_bridge: /dev" not in text(out) and launcher.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            feed(esp32, work, launcher, deadline)
            launcher.send_signal(signal.SIGTERM)
            launcher.wait(timeout=30)
        finally:
            try:
                os.killpg(launcher.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

        said, terminal = answers(work), text(out)
        check(len(said) >= ANSWERS, f"the model was asked about {ANSWERS} windows (got {said}; {terminal[-600:]})")
        check(all("no ECG" in answer for answer in said), f"every window is refused for lack of an ECG (got {said})")
        check("no SBP/DBP will be produced" in terminal and "recording only" in terminal, "the terminal says so")
        check("SBP:" not in terminal, "no number on the terminal")

        sessions = glob.glob(os.path.join(work, "sessions", "*.db"))
        check(len(sessions) == 1, f"one recording is kept (got {sessions})")
        for path in sessions:
            db = sqlite3.connect(path)
            (estimates,) = db.execute("SELECT count(*) FROM bp_estimate").fetchone()
            rows, second, first = db.execute(
                "SELECT count(*), max(ecg) - min(ecg), max(ppg) - min(ppg) FROM sensor_data").fetchone()
            db.close()
            check(estimates == 0, f"no estimate is stored (got {estimates})")
            check(rows > 10 * FS and second > 0.1 and first > 0.1,
                  f"both signals are recorded (got {rows} rows, ranges {second} and {first})")

    if FAILURES:
        print(f"FAIL serial_mode: {len(FAILURES)} of {CHECKS[0]} checks failed")
        return 1
    print(f"PASS serial_mode: {CHECKS[0]} checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
