#!/usr/bin/env python3
"""What the gateway hands to the model and does with the answer.

Feeds bin/gateway numbered samples over TCP (sample k is "k k.5") and puts a
stub in place of bp_infer_service.py that writes down every request.  A window
that skips, repeats or splices samples then shows in the numbers.  No sensor,
no numpy, no ONNX, and no waiting for real time: samples go in as fast as the
gateway takes them.

Usage: test_gateway_windows.py <bin/gateway> <include/bpmon/config.h>
"""
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

GATEWAY, CONFIG_H = os.path.abspath(sys.argv[1]), sys.argv[2]

with open(CONFIG_H) as f:
    config = f.read()
WINDOW, STRIDE = (int(re.search(rf"#define {name}\s+(\d+)", config).group(1))
                  for name in ("BP_WINDOW_SAMPLES", "BP_INFER_STRIDE"))

# One reply per request, in order.  The last is what the previous version of the
# service would answer: two numbers and a status, no interval.
REPLIES = [
    "121.5 81.5 19.9 11.8 calibrated",
    "ERR low signal quality: ppg_flat, ecg_heart_rate [ppg_range=0.00]",
    "118.0 76.0 22.9 13.9 calibrated_lowq",
    "120.0 80.0 calibrated",
    "122.0 82.0 19.9 11.8 calibrated",
]

STUB = f"""
import json, os, struct, sys
replies = {REPLIES!r}
with open(os.environ["STUB_LOG"], "w") as log:
    for reply in replies + ["ERR one request too many"] * 9:
        head = sys.stdin.buffer.read(16)
        if len(head) < 16:
            break
        tag, n, t_end = struct.unpack("<4sId", head)
        v = struct.unpack("<%dd" % (2 * n), sys.stdin.buffer.read(16 * n))
        log.write(json.dumps([tag.decode("latin-1"), n, t_end, v[:n], v[n:]]) + "\\n")
        log.flush()
        print(reply, flush=True)
    sys.stdin.buffer.read()
"""

fails = []
checks = 0


class Stuck(Exception):
    """Something never happened; the steps after it would only time out too."""


def check(cond, what):
    global checks
    checks += 1
    if not cond:
        fails.append(what)
        print("FAIL:", what)


def wait_for(probe, what, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(0.05)
    check(False, f"timed out waiting for {what}")
    raise Stuck


def text(path):
    try:
        with open(path) as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def connect(port):
    return socket.create_connection(("127.0.0.1", port), timeout=10)


def send(sock, first, last):
    """Samples first..last inclusive."""
    sock.sendall("".join(f"{k} {k}.5\n" for k in range(first, last + 1)).encode())


with tempfile.TemporaryDirectory() as tmp:
    os.chdir(tmp)
    with open("stub.py", "w") as f:
        f.write(STUB)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    env = dict(os.environ, BP_PYTHON=sys.executable, BP_SERVICE=os.path.join(tmp, "stub.py"),
               STUB_LOG=os.path.join(tmp, "requests"))
    with open("stdout", "w") as out, open("stderr", "w") as err:
        gateway = subprocess.Popen([GATEWAY, str(port)], env=env, stdout=out, stderr=err,
                                   start_new_session=True)

    def requests(count):
        """The first `count` requests, once they have all arrived."""
        def probe():
            lines = text("requests").splitlines(keepends=True)
            return len(lines) >= count and lines[count - 1].endswith("\n") and lines
        return [json.loads(line) for line in wait_for(probe, f"request {count}")]

    def check_window(k, first):
        """Request number k must be samples first..first+WINDOW-1 and nothing else."""
        got = requests(k)
        check(len(got) == k, f"{len(got)} requests, want {k}")
        tag, n, t_end, ecg, ppg = got[k - 1]
        want = list(range(first, first + WINDOW))
        check(tag == "BPW2" and n == WINDOW, f"request {k}: header {tag!r} {n}")
        check(ecg == want, f"request {k}: ECG {ecg[0]:.0f}..{ecg[-1]:.0f}, want {want[0]}..{want[-1]} unbroken")
        check(ppg == [v + 0.5 for v in want], f"request {k}: PPG {ppg[0]}..{ppg[-1]} does not match the ECG")
        check(0 <= time.monotonic() - t_end < 5, f"request {k}: t_end is not the time of its last sample")

    try:
        wait_for(lambda: "listening" in text("stdout"), "the gateway to listen")
        a = connect(port)

        # A window as soon as there is one, then one every STRIDE samples.
        send(a, 0, WINDOW - 1)
        check_window(1, 0)
        n = WINDOW + STRIDE
        send(a, WINDOW, n - 1)
        check_window(2, STRIDE)

        # A GAP starts over: nothing from before it may reach the model.
        send(a, n, n + 999)
        a.sendall(b"GAP\n")
        first = 100_000
        send(a, first, first + WINDOW - 1)
        check_window(3, first)

        # Something that only opens the port must not disturb the window.
        n = first + WINDOW
        send(a, n, n + 99)
        connect(port).close()
        wait_for(lambda: "Sensor disconnected" in text("gateway.log"), "the probe to be logged")
        send(a, n + 100, n + STRIDE - 1)
        check_window(4, first + STRIDE)

        # The sensor dies halfway through the line that would complete a window,
        # and is restarted.  Half a number is not a sample, and the new samples
        # do not follow on from the old ones.
        n = first + WINDOW + STRIDE
        send(a, n, n + STRIDE - 2)
        a.sendall(f"{n + STRIDE - 1} 1".encode())
        a.close()
        wait_for(lambda: text("gateway.log").count("Sensor disconnected") >= 2, "the disconnect")
        b = connect(port)
        first = 200_000
        send(b, first, first + WINDOW - 1)
        check_window(5, first)

        wait_for(lambda: text("stdout").count("SBP:") >= 3, "three estimates on stdout")
        b.close()
    except Stuck:
        pass
    finally:
        gateway.send_signal(signal.SIGINT)
        try:
            status = gateway.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(gateway.pid, signal.SIGKILL)  # its logger and the stub as well
            gateway.wait()
            status = "timeout"

    check(status == 0, f"gateway exit status {status}: {text('stderr').strip()}")

    printed = [line for line in text("stdout").splitlines() if line.startswith("SBP:")]
    want = [
        "SBP: 121.5 mmHg   DBP: 81.5 mmHg   (calibrated)"
        "   90% range: SBP 102-141, DBP 70-93",
        "SBP: 118.0 mmHg   DBP: 76.0 mmHg   (calibrated_lowq)"
        "   90% range: SBP 95-141, DBP 62-90   <-- MODEL WARNING, do not trust",
        "SBP: 122.0 mmHg   DBP: 82.0 mmHg   (calibrated)"
        "   90% range: SBP 102-142, DBP 70-94",
    ]
    check(printed == want, "estimates printed:\n  " + "\n  ".join(printed))

    log = text("gateway.log")
    check("low signal quality: ppg_flat, ecg_heart_rate [ppg_range=0.00]" in log,
          "the full reason for a refused window is not in the log")
    check("unparsable model reply: 120.0 80.0 calibrated" in log,
          "a reply without the interval was not refused")
    check(log.count("inference window discarded") == 2,
          f"{log.count('inference window discarded')} discarded windows logged, want 2 "
          "(the GAP and the restart)")

    dbs = [os.path.join("sessions", f) for f in os.listdir("sessions")] if os.path.isdir("sessions") else []
    dbs = [f for f in dbs + ["current_session.db"] if f.endswith(".db") and os.path.isfile(f)]
    check(dbs, "no session database left")
    if dbs:
        rows = sqlite3.connect(dbs[0]).execute(
            "SELECT sbp, dbp, status FROM bp_estimate ORDER BY id").fetchall()
        check(rows == [(121.5, 81.5, "calibrated"), (118.0, 76.0, "calibrated_lowq"),
                       (122.0, 82.0, "calibrated")], f"stored estimates: {rows}")

    os.chdir("/")

if fails:
    print(f"FAIL test_gateway_windows ({len(fails)}/{checks} checks failed)")
    sys.exit(1)
print(f"PASS test_gateway_windows ({checks} checks)")
