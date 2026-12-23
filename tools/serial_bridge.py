#!/usr/bin/env python3
"""Serial -> TCP bridge: an ESP32 PPG front-end as a sensor for bin/gateway.

Stands in for bin/sensor.  It reads framed samples from a serial port, drops
anything damaged, and forwards what is left to the gateway in the gateway's
own wire format, "<ecg> <ppg>\\n" per sample.  Standard library only.

ESP32 -> Pi frame (one per sample, see firmware/esp32_ppg/esp32_ppg.ino):

    $<seq>,<aux>,<ppg>*<HH>\\n

  seq   uint16, advances once per 125 Hz tick whether or not the sample was
        sent, so a missing seq is a missing sample.
  aux   second PPG channel, volts.  Goes to the gateway's "ecg" slot and is
        stored in that column.
  ppg   first PPG channel, volts.
  HH    two hex digits, XOR of every byte between '$' and '*'.

  "#BOOT" on its own line announces an ESP reset.

Record only.  The model needs a real ECG, and a second PPG in its place passes
the quality check and gives a normal-looking number that means nothing.  Start
this through `./blood_pressure --serial`, which switches the estimates off
(BP_NO_ECG).

Why this exists as more than a copy loop.  The failure this codebase keeps
hitting is a confident wrong number with no sign anything went wrong.  A
dropped or corrupted serial line must not shorten the signal silently: the
gateway counts samples, not time, so a stretch with a hole would still be
treated as unbroken.  Every sample the bridge cannot deliver
intact is therefore replaced by a GAP line, which keeps the sequence position
and makes the gateway discard the window in progress.
"""

import argparse
import math
import os
import select
import signal
import socket
import sys
import termios
import time

SEQ_MOD = 1 << 16

# Beyond this many missing samples the bridge sends one GAP and resynchronises
# instead of replaying them all: 10 s of signal is already lost by then.
MAX_GAP = 1250

# No valid sample for this long: the next one starts a new stretch.
STALL_SECONDS = 1.0

GAP_LINE = "GAP\n"


def xor_checksum(payload):
    """XOR of the bytes of an ASCII string, as the firmware computes it."""
    value = 0
    for byte in payload.encode("ascii", "replace"):
        value ^= byte
    return value


def parse_line(raw):
    """Classify one received line.

    Returns ("sample", seq, aux, ppg), ("boot",), or None for anything that is
    not a well-formed frame (ROM boot text, truncated lines, bad checksum,
    non-finite numbers).
    """
    line = raw.strip()

    if line == "#BOOT":
        return ("boot",)

    if not line.startswith("$") or "*" not in line:
        return None

    payload, _, tail = line[1:].rpartition("*")

    if len(tail) != 2:
        return None

    try:
        if int(tail, 16) != xor_checksum(payload):
            return None

        fields = payload.split(",")
        if len(fields) != 3:
            return None

        seq = int(fields[0])
        aux = float(fields[1])
        ppg = float(fields[2])
    except ValueError:
        return None

    if not 0 <= seq < SEQ_MOD:
        return None

    if not (math.isfinite(aux) and math.isfinite(ppg)):
        return None

    return ("sample", seq, aux, ppg)


class Framer:
    """Turns received lines into the lines to send to the gateway."""

    def __init__(self):
        self.last_seq = None
        self.last_time = None
        self.samples = 0
        self.gaps = 0        # GAP lines emitted
        self.rejected = 0    # lines that looked like frames but were damaged
        self.junk = 0        # lines that were not frames at all
        self.resyncs = 0

    def feed(self, raw, now):
        """Process one line; return the list of lines to forward."""
        parsed = parse_line(raw)

        if parsed is None:
            if raw.strip().startswith("$"):
                self.rejected += 1
            else:
                self.junk += 1
            return []

        if parsed[0] == "boot":
            # The ESP restarted: its seq restarts too and everything in flight
            # is gone.  One GAP is enough to discard the window in progress.
            self.last_seq = None
            self.last_time = None
            self.gaps += 1
            return [GAP_LINE]

        _, seq, aux, ppg = parsed
        out = []

        stalled = (self.last_time is not None and
                   now - self.last_time > STALL_SECONDS)

        if self.last_seq is None:
            pass                              # first sample: just a baseline
        elif stalled:
            out.append(GAP_LINE)
            self.gaps += 1
            self.resyncs += 1
        else:
            missed = (seq - self.last_seq - 1) % SEQ_MOD

            if missed > MAX_GAP:
                # Duplicate, reordered, or a very long hole.
                out.append(GAP_LINE)
                self.gaps += 1
                self.resyncs += 1
            else:
                out.extend([GAP_LINE] * missed)
                self.gaps += missed

        self.last_seq = seq
        self.last_time = now
        self.samples += 1
        out.append("%.6f %.6f\n" % (aux, ppg))
        return out


def open_serial(path, baud):
    """Open a serial device raw, 8N1, no flow control, non-blocking."""
    speed = getattr(termios, "B%d" % baud, None)

    if speed is None:
        raise ValueError("unsupported baud rate: %d" % baud)

    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)

    attrs[0] = 0                                           # iflag
    attrs[1] = 0                                           # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # cflag
    attrs[3] = 0                                           # lflag
    attrs[4] = speed
    attrs[5] = speed
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 0

    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIFLUSH)
    return fd


def connect_gateway(host, port, wait_s=10.0):
    deadline = time.monotonic() + wait_s

    while True:
        try:
            sock = socket.create_connection((host, port), timeout=2.0)
            break
        except OSError as exc:
            if time.monotonic() >= deadline:
                raise SystemExit("cannot connect to gateway %s:%d: %s" %
                                 (host, port, exc))
            time.sleep(0.2)

    sock.settimeout(None)
    # One short line per sample: without this Nagle holds lines back.
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock


def run(fd, sock, stats_interval=10.0):
    framer = Framer()
    buf = b""
    last_report = time.monotonic()
    reported = (0, 0, 0)

    while True:
        ready, _, _ = select.select([fd], [], [], 1.0)
        now = time.monotonic()

        if ready:
            chunk = os.read(fd, 4096)

            if not chunk:
                raise SystemExit("serial port closed")

            buf += chunk

            if len(buf) > 4096 and b"\n" not in buf:
                buf = b""                       # no newline in 4 KB: noise
                framer.junk += 1

            *lines, buf = buf.split(b"\n")
            out = []

            for line in lines:
                out.extend(framer.feed(line.decode("ascii", "replace"), now))

            if out:
                sock.sendall("".join(out).encode("ascii"))

        if now - last_report >= stats_interval:
            last_report = now
            state = (framer.gaps, framer.rejected, framer.resyncs)

            # Stay quiet while nothing is wrong; print once per change.
            if state != reported:
                reported = state
                print("serial_bridge: %d samples, %d GAP sent, %d damaged "
                      "frames, %d resyncs, %d junk lines" %
                      (framer.samples, framer.gaps, framer.rejected,
                       framer.resyncs, framer.junk),
                      file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(
        description="Forward ESP32 PPG frames from a serial port to bin/gateway.")
    parser.add_argument("device", help="serial device, e.g. /dev/ttyUSB0 or "
                                       "/dev/serial0")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1234)
    parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args()

    # Exit cleanly on SIGTERM so the caller's cleanup does not print a trace.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    # ./blood_pressure starts this again every 3 s: an unplugged cable is one line, not a trace.
    try:
        fd = open_serial(args.device, args.baud)
    except (OSError, termios.error, ValueError) as exc:
        raise SystemExit("serial_bridge: cannot open %s: %s" % (args.device, exc))
    sock = connect_gateway(args.host, args.port)

    print("serial_bridge: %s @ %d baud -> %s:%d" %
          (args.device, args.baud, args.host, args.port), flush=True)

    try:
        run(fd, sock)
    except KeyboardInterrupt:
        pass
    except (BrokenPipeError, ConnectionResetError):
        print("serial_bridge: gateway closed the connection", file=sys.stderr)
        return 1
    except OSError as exc:
        print("serial_bridge: lost %s: %s" % (args.device, exc), file=sys.stderr)
        return 1
    finally:
        sock.close()
        os.close(fd)

    return 0


if __name__ == "__main__":
    sys.exit(main())
