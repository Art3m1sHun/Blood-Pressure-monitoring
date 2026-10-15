#!/usr/bin/env python3
"""sensor_iio against a fake IIO tree: no kernel, no hardware.

Builds a sysfs-shaped directory laid out like the mainline ti-ads1015 driver
(rpi-6.18.y): single-ended AINn is in_voltageN with scan_index = mux address
(4..7), differential pairs are in_voltageA-voltageB (0..3), timestamp is 8,
and only one channel may be buffered.  The replay file holds 16-byte records
(s16, padding, s64 timestamp) with a deliberate hole in the timestamps.  It
runs bin/sensor_iio runs bin/sensor_iio against a local TCP listener, and checks what
the gateway would have received:
  * every record turned into one "0.000000 <ppg>" line (PPG only)
  * exactly one GAP, placed before the sample that follows the hole
  * the program configured the attributes it is responsible for
"""
import os, socket, struct, subprocess, sys, tempfile, threading

BIN = sys.argv[1]
PERIOD = 8_000_000
SCALE_MV = 0.125

# (ppg_raw, ts) -- samples 0..11 with 5 and 6 missing from the stream.
records = []
for i in range(12):
    if i in (5, 6):
        continue
    records.append((-200 - i, 5_000_000_000 + i * PERIOD))


def wr(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


with tempfile.TemporaryDirectory() as tmp:
    sysfs = os.path.join(tmp, "iio")
    devdir = os.path.join(tmp, "dev")
    os.makedirs(devdir)
    dev = os.path.join(sysfs, "iio:device0")
    trig = os.path.join(sysfs, "trigger0")

    wr(os.path.join(dev, "name"), "ads1115\n")
    wr(os.path.join(trig, "name"), "bpmon-hrtimer\n")
    wr(os.path.join(trig, "sampling_frequency"), "0\n")
    chans = [("in_voltage0-voltage1", 0), ("in_voltage0-voltage3", 1),
             ("in_voltage1-voltage3", 2), ("in_voltage2-voltage3", 3),
             ("in_voltage0", 4), ("in_voltage1", 5), ("in_voltage2", 6),
             ("in_voltage3", 7)]
    for base, idx in chans:
        wr(os.path.join(dev, f"{base}_scale"), f"{SCALE_MV}\n")
        wr(os.path.join(dev, f"{base}_sampling_frequency"), "860\n")
        wr(os.path.join(dev, "scan_elements", f"{base}_type"), "le:s16/16>>0\n")
        wr(os.path.join(dev, "scan_elements", f"{base}_index"), f"{idx}\n")
        wr(os.path.join(dev, "scan_elements", f"{base}_en"), "0\n")
    # Left over from an earlier run; the driver would refuse a second channel.
    wr(os.path.join(dev, "scan_elements", "in_voltage0_en"), "1\n")
    wr(os.path.join(dev, "scan_elements", "in_timestamp_type"), "le:s64/64>>0\n")
    wr(os.path.join(dev, "scan_elements", "in_timestamp_index"), "8\n")
    wr(os.path.join(dev, "scan_elements", "in_timestamp_en"), "0\n")
    wr(os.path.join(dev, "buffer", "enable"), "0\n")
    wr(os.path.join(dev, "buffer", "length"), "2\n")
    wr(os.path.join(dev, "trigger", "current_trigger"), "\n")
    wr(os.path.join(dev, "current_timestamp_clock"), "realtime\n")

    with open(os.path.join(devdir, "iio:device0"), "wb") as f:
        for ppg, ts in records:
            f.write(struct.pack("<h6xq", ppg, ts))

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    got = bytearray()

    def serve():
        conn, _ = srv.accept()
        while True:
            d = conn.recv(4096)
            if not d:
                break
            got.extend(d)

    t = threading.Thread(target=serve)
    t.start()

    env = dict(os.environ, BP_IIO_SYSFS=sysfs, BP_IIO_DEVDIR=devdir)
    r = subprocess.run([BIN, "127.0.0.1", str(port)], env=env,
                       capture_output=True, text=True, timeout=20)
    t.join(timeout=5)

    fails = []

    def check(cond, msg):
        if not cond:
            fails.append(msg)

    check(r.returncode == 0, f"exit status {r.returncode}: {r.stderr.strip()}")

    lines = got.decode().splitlines()
    gaps = [i for i, l in enumerate(lines) if l == "GAP"]
    samples = [l for l in lines if l != "GAP"]
    check(len(samples) == len(records), f"{len(samples)} sample lines, want {len(records)}")
    check(len(gaps) == 1, f"{len(gaps)} GAP markers, want 1")
    if gaps and len(samples) == len(records):
        # GAP precedes the first sample after the hole (record index 5 in the stream).
        check(gaps[0] == 5, f"GAP at line {gaps[0]}, want 5")
        e, p = (float(x) for x in samples[0].split())
        check(e == 0.0, f"ecg slot should be 0 in PPG-only mode: {e}")
        check(abs(p - (-200) * SCALE_MV / 1000) < 1e-6, f"ppg scaling: {p}")

    def rd(*parts):
        with open(os.path.join(*parts)) as f:
            return f.read().strip()

    check(rd(trig, "sampling_frequency") == "125", "trigger frequency not set to 125")
    en = {b: rd(dev, "scan_elements", f"{b}_en") for b, _ in chans}
    check(en["in_voltage1"] == "1", "ppg channel (in_voltage1) not enabled")
    check(sum(v == "1" for v in en.values()) == 1, f"more than one channel enabled: {en}")
    check(rd(dev, "scan_elements", "in_timestamp_en") == "1", "timestamp not enabled")
    check(rd(dev, "current_timestamp_clock") == "monotonic", "timestamp clock not monotonic")
    check(rd(dev, "buffer", "length") == "256", "buffer length not set")
    check(rd(dev, "buffer", "enable") == "0", "buffer left enabled after exit")
    check(rd(dev, "trigger", "current_trigger") == "", "trigger left bound after exit")
    check("1 discontinuity (2 samples lost)" in r.stderr, f"summary missing: {r.stderr.strip()}")

    # A data rate that leaves samples stale must be refused (driver default 128).
    wr(os.path.join(dev, "in_voltage1_sampling_frequency"), "128\n")
    r3 = subprocess.run([BIN, "127.0.0.1", "1"], env=env, capture_output=True,
                        text=True, timeout=20)
    check(r3.returncode != 0 and "need at least 475" in r3.stderr,
          f"low data rate was not refused: {r3.stderr.strip()}")
    wr(os.path.join(dev, "in_voltage1_sampling_frequency"), "860\n")

    # A layout the decoder cannot handle must be refused, not guessed at.
    wr(os.path.join(dev, "scan_elements", "in_voltage1_type"), "le:u12/16>>4\n")
    r2 = subprocess.run([BIN, "127.0.0.1", "1"], env=env, capture_output=True,
                        text=True, timeout=20)
    check(r2.returncode != 0 and "expected 'le:s16/16>>0'" in r2.stderr,
          f"bad scan type was not refused: {r2.stderr.strip()}")

if fails:
    for f in fails:
        print("FAIL:", f)
    sys.exit(1)
print("PASS test_sensor_iio")
