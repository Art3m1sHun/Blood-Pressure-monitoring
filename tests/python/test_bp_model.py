"""Verifies the ONNX blood-pressure model and the service that wraps it.

Run directly (no pytest needed):
    python tests/python/test_bp_model.py
or through CTest:
    ctest -R python
"""

import io
import os
import struct
import subprocess
import sys

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(REPO_ROOT, "model_ai")
SERVICE = os.path.join(MODEL_DIR, "bp_infer_service.py")

sys.path.insert(0, MODEL_DIR)

import bp_infer  # noqa: E402
from bp_infer_service import (  # noqa: E402
    BPInferenceService,
    choose_model_dir,
    load_calibration,
    load_threads,
    synthetic_ppg,
)

FAILURES = []
CHECKS = [0]

BLOCK_S = bp_infer.BLOCK / bp_infer.FS


def check(cond, what):
    CHECKS[0] += 1
    if not cond:
        FAILURES.append(what)
        print(f"    FAIL {what}")


class env:
    """Sets/clears environment variables for the duration of a block."""

    def __init__(self, **values):
        self.values = values
        self.saved = {}

    def __enter__(self):
        for k, v in self.values.items():
            self.saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


NO_CALIB = dict(BP_CALIB_SBP=None, BP_CALIB_DBP=None, BP_MODEL_DIR=None, BP_PPG_INVERT=None,
                BP_THREADS=None)


def make_service(**values):
    settings = dict(NO_CALIB, **values)
    with env(**settings):
        return BPInferenceService(clock=lambda: 0.0)


def run_blocks(service, count, first=0, ppg=None):
    """Feeds `count` consecutive 10 s blocks; returns the response lines."""
    lines = []
    for k in range(first, first + count):
        block = synthetic_ppg(seed=k) if ppg is None else ppg
        lines.append(service.predict_window(None, block, t_end=(k + 1) * BLOCK_S))
    return lines


def parse(line):
    sbp, dbp, status = line.split()
    return float(sbp), float(dbp), status


# ---------------------------------------------------------------------------


def test_model_assets_are_consistent():
    check(bp_infer.FS == 125.0, "model sample rate is 125 Hz (matches BP_FS_HZ)")
    check(bp_infer.BLOCK == 1250, "block is 1250 samples (matches BP_WINDOW_SAMPLES)")

    for variant in ("n130", "full"):
        d = os.path.join(MODEL_DIR, "models", variant)
        for name in ("encoder.onnx", "head.onnx", "conformal.json"):
            check(os.path.isfile(os.path.join(d, name)), f"models/{variant}/{name} present")


def test_population_prediction_is_plausible():
    service = make_service()
    lines = run_blocks(service, 3)

    for line in lines:
        check(not line.startswith("ERR"), f"clean window accepted (got {line!r})")
        if line.startswith("ERR"):
            continue
        sbp, dbp, status = parse(line)
        check(70.0 <= sbp <= 220.0, f"SBP in model range (got {sbp})")
        check(30.0 <= dbp <= 150.0, f"DBP plausible (got {dbp})")
        check(sbp > dbp, f"SBP above DBP (got {sbp}/{dbp})")
        check(status == "population", f"no cuff means population mode (got {status})")


def test_prediction_is_deterministic():
    a = run_blocks(make_service(), 2)
    b = run_blocks(make_service(), 2)
    check(a == b, "same blocks give the same estimates")


def test_bad_windows_are_rejected_not_guessed():
    service = make_service()
    rng = np.random.default_rng(1)

    cases = {
        "white noise": rng.standard_normal(bp_infer.BLOCK),
        "flat line": np.full(bp_infer.BLOCK, 1.5),
        "inverted pulse": -synthetic_ppg(),
    }
    for name, block in cases.items():
        line = service.predict_window(None, block, t_end=BLOCK_S)
        check(line.startswith("ERR low PPG quality"), f"{name} rejected (got {line!r})")

    line = service.predict_window(None, synthetic_ppg()[:-1], t_end=BLOCK_S)
    check(line.startswith("ERR expected 1250"), f"short window rejected (got {line!r})")

    nan_block = synthetic_ppg()
    nan_block[100] = np.nan
    line = service.predict_window(None, nan_block, t_end=BLOCK_S)
    check(line.startswith("ERR") and "NaN" in line, f"NaN window rejected (got {line!r})")

    inverted = service.predict_window(None, -synthetic_ppg(), t_end=BLOCK_S)
    check("BP_PPG_INVERT" in inverted, "inverted pulse names the fix")


def test_ppg_invert_option():
    service = make_service(BP_PPG_INVERT="1")
    line = service.predict_window(None, -synthetic_ppg(), t_end=BLOCK_S)
    check(not line.startswith("ERR"), f"BP_PPG_INVERT=1 accepts a flipped sensor (got {line!r})")


def test_calibration_anchors_after_k_anchor_clean_blocks():
    service = make_service(BP_CALIB_SBP="118", BP_CALIB_DBP="76")
    k = bp_infer.K_ANCHOR
    lines = run_blocks(service, k + 2)

    # No number while the anchor is being built: a population guess here
    # would be reported under a calibrated session.
    for line in lines[:k]:
        check(line.startswith("ERR calibrating"), f"no estimate before the anchor (got {line!r})")

    for line in lines[k:]:
        check(not line.startswith("ERR"), f"estimate once anchored (got {line!r})")
        if not line.startswith("ERR"):
            sbp, dbp, status = parse(line)
            check(status == "calibrated", f"anchored run reports calibrated (got {status})")
            # The synthetic pulse does not change, so the estimate must sit on
            # the cuff reading it was anchored to.
            check(abs(sbp - 118) < 10 and abs(dbp - 76) < 10,
                  f"estimate tracks the cuff anchor (got {sbp}/{dbp})")


def test_calibration_shifts_the_result():
    low = make_service(BP_CALIB_SBP="105", BP_CALIB_DBP="65")
    high = make_service(BP_CALIB_SBP="128", BP_CALIB_DBP="85")
    a = parse(run_blocks(low, 4)[-1])
    b = parse(run_blocks(high, 4)[-1])
    check(b[0] - a[0] > 10, f"higher cuff SBP gives higher SBP ({a[0]} -> {b[0]})")
    check(b[1] - a[1] > 8, f"higher cuff DBP gives higher DBP ({a[1]} -> {b[1]})")


def test_calibration_fails_loudly_without_clean_ppg():
    service = make_service(BP_CALIB_SBP="118", BP_CALIB_DBP="76")
    noise = np.random.default_rng(2).standard_normal(bp_infer.BLOCK)
    # 2 min of unusable signal: the cuff reading expires unanchored.
    run_blocks(service, 13, ppg=noise)
    line = run_blocks(service, 1, first=13)[0]
    check(line.startswith("ERR calibration failed"),
          f"expired calibration is reported, not silently dropped (got {line!r})")


def test_cuff_above_range_selects_wide_model():
    with env(**NO_CALIB):
        check(choose_model_dir(None).endswith("n130"), "default model is n130")
        check(choose_model_dir(125.0).endswith("n130"), "cuff 125 keeps n130")
        check(choose_model_dir(150.0).endswith("full"), "cuff 150 switches to full")
    with env(BP_MODEL_DIR="models/n130"):
        check(choose_model_dir(150.0) == "models/n130", "BP_MODEL_DIR overrides the choice")

    # Forced onto n130 with an out-of-range cuff: estimate is flagged.
    service = make_service(BP_CALIB_SBP="150", BP_CALIB_DBP="90", BP_MODEL_DIR="models/n130")
    line = run_blocks(service, 4)[-1]
    check(line.endswith("calibrated_lowq"), f"out-of-range cuff is flagged (got {line!r})")


def test_environment_calibration_parsing():
    with env(**NO_CALIB):
        check(load_calibration() == (False, None, None), "no env means population mode")

    with env(BP_CALIB_SBP="118", BP_CALIB_DBP="76"):
        check(load_calibration() == (True, 118.0, 76.0), "both env vars parsed")

    for bad in (dict(BP_CALIB_SBP="118", BP_CALIB_DBP=None),
                dict(BP_CALIB_SBP="76", BP_CALIB_DBP="118"),
                dict(BP_CALIB_SBP="abc", BP_CALIB_DBP="76")):
        with env(**bad):
            try:
                load_calibration()
                check(False, f"invalid calibration {bad} raises")
            except ValueError:
                check(True, f"invalid calibration {bad} raises")


def test_threads_option():
    with env(BP_THREADS=None):
        check(load_threads() == 1, "BP_THREADS unset means 1 thread")
    with env(BP_THREADS="2"):
        check(load_threads() == 2, "BP_THREADS=2 parsed")

    for bad in ("0", "-1", "two", "1.5"):
        with env(BP_THREADS=bad):
            try:
                load_threads()
                check(False, f"BP_THREADS={bad!r} raises")
            except ValueError:
                check(True, f"BP_THREADS={bad!r} raises")

    one = run_blocks(make_service(), 3)
    two = run_blocks(make_service(BP_THREADS="2"), 3)
    check(one == two, f"2 threads give the same answers as 1 ({one} vs {two})")


def request_bytes(ppg):
    n = len(ppg)
    ecg = np.zeros(n)
    return struct.pack("<I", n) + ecg.astype("<f8").tobytes() + np.asarray(ppg).astype("<f8").tobytes()


def test_wire_protocol_round_trip():
    """Drives serve() exactly as src/ai/bp_worker.c does: uint32 count, then
    N float64 ECG, then N float64 PPG; expects one text line back."""
    service = make_service()
    good = request_bytes(synthetic_ppg())
    short = request_bytes(synthetic_ppg()[:1000])

    # The service must stay framed across requests, including rejected ones.
    stdin = io.BytesIO(good + short + good)
    stdout = io.StringIO()

    rc = service.serve(stdin=stdin, stdout=stdout)
    check(rc == 0, "service exits cleanly at end of stream")

    lines = stdout.getvalue().strip().split("\n")
    check(len(lines) == 3, f"one response line per request (got {len(lines)})")
    check(len(lines[0].split()) == 3 and len(lines[2].split()) == 3, "estimates are well formed")
    check(lines[1].startswith("ERR"), "wrong-length window answered with ERR")


def test_service_runs_as_a_subprocess():
    """The gateway forks this exact command line; make sure it works from a
    cold start, including asset loading."""
    proc = subprocess.run(
        [sys.executable, SERVICE],
        input=request_bytes(synthetic_ppg()),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=REPO_ROOT,
        env={k: v for k, v in os.environ.items() if k not in NO_CALIB},
        timeout=180,
    )

    out = proc.stdout.decode().strip()
    check(proc.returncode == 0, f"service exited 0 (got {proc.returncode})")
    check(
        len(out.split()) == 3 and not out.startswith("ERR"),
        f"subprocess produced an estimate (got {out!r})",
    )


def test_bad_calibration_fails_at_startup():
    proc = subprocess.run(
        [sys.executable, SERVICE],
        input=b"",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=REPO_ROOT,
        env=dict(os.environ, BP_CALIB_SBP="118", BP_CALIB_DBP=""),
        timeout=180,
    )
    check(proc.returncode == 1, "half-set calibration stops the service")
    check(b"must be set together" in proc.stderr, "and says why on stderr")


def main():
    tests = [
        test_model_assets_are_consistent,
        test_population_prediction_is_plausible,
        test_prediction_is_deterministic,
        test_bad_windows_are_rejected_not_guessed,
        test_ppg_invert_option,
        test_calibration_anchors_after_k_anchor_clean_blocks,
        test_calibration_shifts_the_result,
        test_calibration_fails_loudly_without_clean_ppg,
        test_cuff_above_range_selects_wide_model,
        test_environment_calibration_parsing,
        test_threads_option,
        test_wire_protocol_round_trip,
        test_service_runs_as_a_subprocess,
        test_bad_calibration_fails_at_startup,
    ]

    for test in tests:
        print(f"  {test.__name__}")
        test()

    if FAILURES:
        print(f"FAIL bp_model ({len(FAILURES)}/{CHECKS[0]} checks failed)")
        return 1

    print(f"PASS bp_model ({CHECKS[0]} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
