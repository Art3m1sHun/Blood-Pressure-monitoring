"""Checks the GUI's pulse-rate estimate (bpmon_shared.core.estimate_pulse_rate).

Run directly (no pytest needed):
    python tests/python/test_pulse_rate.py
"""

import math
import os
import random
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_ROOT)

from bpmon_shared.core import estimate_pulse_rate  # noqa: E402

FS = 125.0
FAILURES = []
CHECKS = [0]


def check(cond, what):
    CHECKS[0] += 1
    if not cond:
        FAILURES.append(what)
        print(f"    FAIL {what}")


# One beat of conditioned PPG from the ADS1115 board (2026-10-07, 69 bpm,
# every 5th sample): a slow broad bump, then the sharp peak about 0.3 s later.
BOARD_BEAT = [-1.31, -1.04, -0.69, -0.45, -0.28, -0.12, 0.02, 0.16, 0.29, 0.39, 0.46,
              0.48, 0.47, 0.43, 0.37, 0.32, 0.50, 1.16, 1.44, 0.64, -0.38, -0.90]


def tile(beat, bpm, seconds=8.0):
    """Repeats one beat, stretched to the given rate, linearly interpolated."""
    period = 60.0 / bpm
    n = len(beat)
    out = []
    for k in range(int(seconds * FS)):
        x = ((k / FS) % period) / period * n
        i = int(x)
        frac = x - i
        out.append(beat[i] * (1 - frac) + beat[(i + 1) % n] * frac)
    return out


def pulse_train(bpm, seconds=8.0):
    """Clean single-peaked pulse."""
    period = 60.0 / bpm
    out = [math.exp(-((((k / FS) % period) - 0.15) / 0.05) ** 2) for k in range(int(seconds * FS))]
    mean = sum(out) / len(out)
    return [v - mean for v in out]


def test_board_pulse_shape():
    # The bump crosses 60 % of the span about 0.3 s before the peak. Counted
    # as a beat of its own, it made every window look irregular below ~70 bpm
    # and the GUI never showed a rate.
    for bpm in (50, 60, 69, 90, 110):
        rate = estimate_pulse_rate(tile(BOARD_BEAT, bpm))
        check(rate is not None and abs(rate - bpm) < 2,
              f"board pulse at {bpm} bpm reads {bpm} (got {rate})")


def test_plain_pulse():
    for bpm in (45, 72, 120, 170):
        rate = estimate_pulse_rate(pulse_train(bpm))
        check(rate is not None and abs(rate - bpm) < 2, f"{bpm} bpm reads {bpm} (got {rate})")


def test_garbage_gives_no_rate():
    check(estimate_pulse_rate([0.0] * 1000) is None, "flat trace gives no rate")
    check(estimate_pulse_rate(pulse_train(72, seconds=2.0)) is None,
          "under 3 s of signal gives no rate")

    rng = random.Random(0)
    false_rates = 0
    for _ in range(200):
        noise = [rng.gauss(0.0, 1.0) for _ in range(1000)]
        # Crude 3-tap smoothing so the noise has PPG-like local maxima.
        smooth = [sum(noise[max(0, i - 3):i + 4]) for i in range(len(noise))]
        false_rates += estimate_pulse_rate(smooth) is not None
    check(false_rates == 0, f"noise gives no rate ({false_rates}/200 did)")


def main():
    tests = [
        test_board_pulse_shape,
        test_plain_pulse,
        test_garbage_gives_no_rate,
    ]

    for test in tests:
        print(f"  {test.__name__}")
        test()

    if FAILURES:
        print(f"FAIL pulse_rate ({len(FAILURES)}/{CHECKS[0]} checks failed)")
        return 1

    print(f"PASS pulse_rate ({CHECKS[0]} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
