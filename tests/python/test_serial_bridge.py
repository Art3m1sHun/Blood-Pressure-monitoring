"""tools/serial_bridge.py: frame parsing and gap handling (stdlib only)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))

import serial_bridge as sb  # noqa: E402


def frame(seq, aux=1.0, ppg=2.0):
    body = "%d,%.5f,%.5f" % (seq, aux, ppg)
    return "$%s*%02X" % (body, sb.xor_checksum(body))


def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)


def samples(lines):
    return [l for l in lines if l != sb.GAP_LINE]


def gaps(lines):
    return [l for l in lines if l == sb.GAP_LINE]


def test_parse():
    check(sb.parse_line(frame(7, 1.5, 2.5)) == ("sample", 7, 1.5, 2.5), "valid frame")
    check(sb.parse_line("#BOOT") == ("boot",), "boot marker")

    good = frame(7)
    bad_sum = good[:-2] + ("00" if good[-2:] != "00" else "01")
    check(sb.parse_line(bad_sum) is None, "bad checksum rejected")
    check(sb.parse_line(good[:-3]) is None, "truncated frame rejected")
    check(sb.parse_line("ets Jun  8 2016 00:22:57") is None, "ROM text ignored")
    check(sb.parse_line("") is None, "empty line ignored")

    for bad in ("nan", "inf", "-inf"):
        body = "1,%s,2.0" % bad
        line = "$%s*%02X" % (body, sb.xor_checksum(body))
        check(sb.parse_line(line) is None, "%s rejected" % bad)

    body = "70000,1.0,2.0"
    check(sb.parse_line("$%s*%02X" % (body, sb.xor_checksum(body))) is None,
          "seq out of range rejected")


def test_in_order():
    f = sb.Framer()
    out = []
    for i in range(5):
        out += f.feed(frame(i), now=i * 0.008)
    check(gaps(out) == [] and len(samples(out)) == 5, "no gaps when in order")
    check(samples(out)[0] == "1.000000 2.000000\n", "output format")


def test_dropped_line_becomes_gap():
    f = sb.Framer()
    f.feed(frame(10), 0.0)
    out = f.feed(frame(13), 0.03)            # 11 and 12 never arrived
    check(len(gaps(out)) == 2 and len(samples(out)) == 1, "two gaps then sample")
    check(out[-1] != sb.GAP_LINE, "sample follows the gaps")


def test_corrupt_line_becomes_gap_via_seq():
    f = sb.Framer()
    f.feed(frame(1), 0.0)
    broken = frame(2)[:-2] + "ZZ"
    check(f.feed(broken, 0.008) == [], "corrupt frame forwards nothing")
    out = f.feed(frame(3), 0.016)
    check(len(gaps(out)) == 1, "the lost sample is reported as one GAP")
    check(f.rejected == 1, "rejected counter")


def test_wraparound():
    f = sb.Framer()
    f.feed(frame(65535), 0.0)
    out = f.feed(frame(0), 0.008)
    check(gaps(out) == [], "65535 -> 0 is consecutive")


def test_boot_and_resync():
    f = sb.Framer()
    f.feed(frame(500), 0.0)
    check(f.feed("#BOOT", 0.1) == [sb.GAP_LINE], "boot sends one GAP")
    out = f.feed(frame(0), 0.2)
    check(gaps(out) == [] and len(samples(out)) == 1, "seq restarts without gaps")

    # Duplicate seq looks like a 65535-sample hole: one GAP, not 65535.
    out = f.feed(frame(0), 0.208)
    check(len(gaps(out)) == 1, "duplicate resyncs with a single GAP")

    # Stall: a long silence marks a new stretch even if seq looks contiguous.
    f2 = sb.Framer()
    f2.feed(frame(1), 0.0)
    out = f2.feed(frame(2), 5.0)
    check(len(gaps(out)) == 1, "stall sends a GAP")


if __name__ == "__main__":
    test_parse()
    test_in_order()
    test_dropped_line_becomes_gap()
    test_corrupt_line_becomes_gap_via_seq()
    test_wraparound()
    test_boot_and_resync()
    print("test_serial_bridge: OK")
