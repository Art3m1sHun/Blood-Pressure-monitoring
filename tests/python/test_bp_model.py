"""Verifies the ONNX blood-pressure model and the service that wraps it.

Run directly (no pytest needed):
    python tests/python/test_bp_model.py
or through CTest:
    ctest -R test_bp_model
"""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(REPO_ROOT, "model_ai")
SERVICE = os.path.join(MODEL_DIR, "bp_infer_service.py")
REFERENCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "selftest_ref.npz")

sys.path.insert(0, MODEL_DIR)

import bp_infer_service as svc  # noqa: E402
import preprocess as pp  # noqa: E402
import stream  # noqa: E402

FS = pp.FS
STRIDE = stream.WIN
FAILURES = []
CHECKS = [0]


def check(cond, what):
    CHECKS[0] += 1
    if not cond:
        FAILURES.append(what)
        print(f"    FAIL {what}")


@contextlib.contextmanager
def env(**values):
    """Sets (or, with None, clears) environment variables for a block."""
    saved = {k: os.environ.get(k) for k in values}

    def apply(settings):
        for k, v in settings.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    apply(values)
    try:
        yield
    finally:
        apply(saved)


CLEAN = dict(BP_CALIB_SBP=None, BP_CALIB_DBP=None, BP_MODEL_DIR=None, BP_PPG_INVERT=None,
             BP_THREADS=None, BP_DEVICE_OFFSET=None)
CUFF = dict(BP_CALIB_SBP="118", BP_CALIB_DBP="76")


def make_service(**values):
    with env(**dict(CLEAN, **values)):
        return svc.BPInferenceService(t_cuff=0.0)


def config_value(name):
    with open(os.path.join(REPO_ROOT, "include", "bpmon", "config.h")) as f:
        return float(re.search(rf"#define {name}\s+([\d.]+)", f.read()).group(1))


WINDOW = int(config_value("BP_WINDOW_SAMPLES"))
ECG, PPG = svc.synthetic(92)


def run(service, ecg=ECG, ppg=PPG, count=4, t0=0.0):
    """Sends `count` windows the way the gateway does; returns (replies, stderr)."""
    lines, err = [], io.StringIO()
    with contextlib.redirect_stderr(err):
        for k in range(count):
            a, b = k * STRIDE, k * STRIDE + WINDOW
            lines.append(service.predict_window(ecg[a:b], ppg[a:b], t0 + (b - 1) / FS))
    return lines, err.getvalue()


def parse(line):
    *numbers, status = line.split()
    return [float(v) for v in numbers], status


# ---------------------------------------------------------------------------


def test_service_runs_as_a_subprocess():
    """The gateway forks this exact command line; make sure it works from a
    cold start, including asset loading.  First, while this process holds no
    model of its own: two at once strain the RAM of a Pi Zero 2 W."""
    requests = b""
    now = svc.time.monotonic()
    for k in range(2):
        a, b = k * STRIDE, k * STRIDE + WINDOW
        requests += request_bytes(ECG[a:b], PPG[a:b], now + b / FS)

    with env(**dict(CLEAN, **CUFF)):
        proc = subprocess.run([sys.executable, SERVICE], input=requests, capture_output=True,
                              cwd=REPO_ROOT, timeout=180)

    lines = proc.stdout.decode().splitlines()
    check(proc.returncode == 0, f"service exited 0 (got {proc.returncode})")
    check(len(lines) == 2 and lines[0].startswith("ERR calibrating") and lines[1].endswith(" calibrated"),
          f"subprocess anchored, then estimated (got {lines}, stderr {proc.stderr.decode()!r})")


def request_bytes(ecg, ppg, t_end, tag=svc.REQUEST_TAG):
    return (svc.REQUEST.pack(tag, len(ecg), t_end)
            + np.asarray(ecg, dtype="<f8").tobytes() + np.asarray(ppg, dtype="<f8").tobytes())


def test_gateway_constants_fit_the_model():
    delay = round(stream.device_ppg_delay() * FS)
    check(config_value("BP_FS_HZ") == FS, "BP_FS_HZ is the model's sample rate")
    check(config_value("BP_INFER_STRIDE") == stream.WIN, "BP_INFER_STRIDE is one scored window")
    check(WINDOW >= stream.PAST + stream.WIN + stream.AHEAD + delay,
          f"BP_WINDOW_SAMPLES ({WINDOW}) covers context, window, look-ahead and PPG delay")

    with open(os.path.join(REPO_ROOT, "include", "bpmon", "bp_worker.h")) as f:
        tag = re.search(r'#define BP_REQUEST_TAG "(\w+)"', f.read()).group(1)
    check(tag.encode() == svc.REQUEST_TAG, "both ends use the same request tag")


def test_front_end_matches_the_training_side():
    """Same model, same front-end, same numbers as on the training PC
    (selftest_ref.npz comes with the model package)."""
    est = stream.StreamingBP(MODEL_DIR)
    est.add_cuff(120.0, 75.0, 15.0)
    est.add_cuff(128.0, 79.0, 55.0)
    got = np.array([[r["t_start"], r["sbp"], r["dbp"], r["sbp_lo"], r["sbp_hi"], r["dbp_lo"], r["dbp_hi"]]
                    for r in est.push(*svc.synthetic(90)) if r["status"] == "ok"])
    want = np.load(REFERENCE)["v"]
    check(got.shape == want.shape, f"same number of estimates ({got.shape} vs {want.shape})")
    if got.shape == want.shape:
        worst = np.abs(got - want).max()
        check(worst < 0.05, f"estimates match the reference (worst difference {worst:.3g} mmHg)")


def test_requests_give_what_a_continuous_stream_gives():
    """The gateway sends self-contained 22 s stretches; the model package was
    written for one endless stream.  The numbers must not depend on which."""
    service = make_service(**CUFF)
    lines, _ = run(service, count=6)

    first = WINDOW - svc.NEED           # where the first request's context starts
    d = service.delay
    delayed = np.concatenate([np.full(d, PPG[0]), PPG[:-d]])
    est = stream.StreamingBP(MODEL_DIR, t0=first / FS)
    est.add_cuff(118.0, 76.0, 0.0)
    reference = est.push(ECG[first:], delayed[first:])[:6]

    check(d == 56, f"device.json's delay is applied (got {d} samples)")
    check(lines[0].startswith("ERR calibrating") and reference[0]["status"] != "ok",
          "the first window only sets the anchor")
    for line, ref in zip(lines[1:], reference[1:]):
        want = [ref["sbp"], ref["dbp"], ref["sbp_hi"] - ref["sbp"], ref["dbp_hi"] - ref["dbp"]]
        check(not line.startswith("ERR") and np.allclose(parse(line)[0], want, atol=0.051),
              f"same estimate as the stream (got {line!r}, want {want})")


def test_estimates_follow_the_cuff():
    results = {}
    for cuff in ((105, 65), (150, 95)):
        lines, _ = run(make_service(BP_CALIB_SBP=str(cuff[0]), BP_CALIB_DBP=str(cuff[1])))
        numbers, status = parse(lines[-1])
        results[cuff] = numbers
        check(status == "calibrated", f"fresh cuff reading gives a plain status (got {status})")
        # The synthetic pulse does not change, so neither should the pressure.
        check(abs(numbers[0] - cuff[0]) < 12 and abs(numbers[1] - cuff[1]) < 12,
              f"estimate stays near the cuff reading {cuff} (got {numbers})")
        check(15 < numbers[2] < 30 and 8 < numbers[3] < 20,
              f"90 % half-widths come with the estimate (got {numbers[2:]})")
    check(results[(150, 95)][0] - results[(105, 65)][0] > 25, f"a higher cuff reads higher ({results})")


def test_no_cuff_means_no_number():
    lines, err = run(make_service())
    check(all(line.startswith("ERR no cuff reading") for line in lines), f"no estimate at all (got {lines})")
    check(err.count("\n") == 1 and "--calib" in err, f"said once, with the fix (got {err!r})")


def test_no_ecg_means_no_number():
    """`./blood_pressure --serial` puts a second PPG where the ECG belongs."""
    second_ppg = 0.8 * np.roll(PPG, -5)
    lines, _ = run(make_service(**CUFF), second_ppg)
    check(any(not line.startswith("ERR") for line in lines),
          f"the quality check alone takes a second PPG for an ECG (got {lines})")

    service = make_service(**dict(CUFF, BP_NO_ECG="1"))
    for name, first in (("second PPG", second_ppg), ("clean ECG", ECG)):
        lines, _ = run(service, first)
        check(all(line.startswith("ERR no ECG") for line in lines), f"BP_NO_ECG, {name}: no estimate (got {lines})")


def test_cuff_age():
    """Time since the cuff reading comes from t_end, not from when the window
    is processed.  The anchor is set in the first minute in each case."""
    service = make_service(**CUFF)
    run(service, count=1)
    fresh, _ = run(service, count=1, t0=20 * 60)
    old, err = run(service, count=1, t0=45 * 60)
    expired, _ = run(service, count=1, t0=241 * 60)
    again, _ = run(service, count=1, t0=242 * 60)

    check(parse(fresh[0])[1] == "calibrated", f"20 min: plain (got {fresh})")
    check(parse(old[0])[1] == "calibrated_lowq" and "30 minutes" in err, f"45 min: flagged (got {old}, {err!r})")
    check(parse(old[0])[0][2] > parse(fresh[0])[0][2], "the interval widens with time")
    check("240 min" in expired[0] and expired[0].startswith("ERR"), f"241 min: no number (got {expired})")
    check("240 min" in again[0] and again[0].startswith("ERR"), f"and it stays that way (got {again})")


def test_calibration_needs_a_good_window_in_time():
    """Two minutes without a usable window: the cuff reading is lost, and that
    must be said rather than silently leaving the session without estimates."""
    service = make_service(**CUFF)
    flat = np.zeros(WINDOW)
    lines, _ = run(service, flat, flat, count=1)
    check(lines[0].startswith("ERR low signal quality"), f"flat window refused (got {lines})")

    lines, err = run(service, count=2, t0=150.0)
    check(all(line.startswith("ERR calibration failed") for line in lines), f"too late to anchor (got {lines})")
    check("restart with a fresh one" in err, f"and says what to do (got {err!r})")


def test_bad_signals_are_refused_not_guessed():
    noise = np.random.default_rng(1).standard_normal(len(ECG))
    flat = np.zeros(len(ECG))
    cases = {                           # name: (ecg, ppg, expected reason)
        "ECG missing (sensor_iio, electrodes off)": (flat, PPG, "ecg_flat"),
        "PPG missing": (ECG, flat, "ppg_flat"),
        "ECG is noise": (noise, PPG, "ecg_"),
        "PPG is noise": (ECG, noise, "ppg_"),
        "PPG upside down": (ECG, -PPG, "ppg_shape_or_inverted"),
    }
    service = make_service(**CUFF)
    run(service, count=1)               # anchored: from here a number is possible

    for name, (ecg, ppg, reason) in cases.items():
        lines, err = run(service, ecg, ppg, count=1, t0=60.0)
        check(lines[0].startswith("ERR low signal quality: ") and reason in lines[0].split(" [")[0],
              f"{name}: refused with {reason} (got {lines})")
        check("signal quality: " in err, f"{name}: reported on stderr (got {err!r})")

    holed = PPG.copy()
    holed[1500] = np.nan
    lines, _ = run(service, ECG, holed, count=1, t0=60.0)
    check("ppg_missing_samples" in lines[0], f"NaN refused (got {lines})")

    line = service.predict_window(ECG[:WINDOW - 100], PPG[:WINDOW - 100], 80.0)
    check(line.startswith("ERR need "), f"short stretch refused (got {line!r})")

    lines, err = run(service, count=1, t0=60.0)
    check(not lines[0].startswith("ERR") and "recovered" in err, f"good signal works again (got {lines}, {err!r})")


def test_upside_down_ppg_names_the_fix():
    service = make_service(**CUFF)
    _, err = run(service, ECG, -PPG, count=4)
    check("BP_PPG_INVERT=1" in err, f"the hint appears (got {err!r})")
    lines, _ = run(make_service(BP_PPG_INVERT="1", **CUFF), ECG, -PPG, count=2)
    check(lines[1].endswith(" calibrated"), f"and works (got {lines})")


def test_impossible_output_is_not_reported():
    service = make_service(**CUFF)
    run(service, count=1)
    real = service.estimator.push
    for sbp, dbp in ((np.nan, 80.0), (400.0, 80.0), (120.0, 10.0), (90.0, 95.0)):
        service.estimator.push = lambda e, p: [dict(real(e, p)[0], sbp=sbp, dbp=dbp)]
        lines, _ = run(service, count=1, t0=60.0)
        check(lines[0].startswith("ERR impossible"), f"{sbp}/{dbp} refused (got {lines})")


def test_configuration_mistakes_stop_the_service():
    """Each of these would otherwise run on with something the operator did not
    ask for.  main() must fail, and say why on stderr: the gateway writes a full
    window before it reads, so an "ERR" on stdout alone would be lost."""
    with tempfile.TemporaryDirectory() as two_models:
        for name in os.listdir(MODEL_DIR):
            if name.endswith((".onnx", ".json")):
                os.symlink(os.path.join(MODEL_DIR, name), os.path.join(two_models, name))
                if "encoder" in name:
                    os.symlink(os.path.join(MODEL_DIR, name), os.path.join(two_models, "old_" + name))

        mistakes = {
            "half a cuff reading": (dict(BP_CALIB_SBP="118"), "must be set together"),
            "SBP below DBP": (dict(BP_CALIB_SBP="76", BP_CALIB_DBP="118"), "not a valid cuff reading"),
            "cuff is not a number": (dict(BP_CALIB_SBP="abc", BP_CALIB_DBP="76"), "abc"),
            "cuff outside the model's range": (dict(BP_CALIB_SBP="300", BP_CALIB_DBP="76"), "implausible"),
            "BP_THREADS=0": (dict(CUFF, BP_THREADS="0"), "BP_THREADS"),
            "offset of the previous model": (dict(CUFF, BP_DEVICE_OFFSET="1"), "BP_DEVICE_OFFSET"),
            "two encoders in the folder": (dict(CUFF, BP_MODEL_DIR=two_models), "exactly one"),
            "no model in the folder": (dict(CUFF, BP_MODEL_DIR=REPO_ROOT), "exactly one"),
        }
        for name, (values, expected) in mistakes.items():
            err = io.StringIO()
            with env(**dict(CLEAN, **values)), contextlib.redirect_stderr(err), \
                    contextlib.redirect_stdout(io.StringIO()):
                rc = svc.main([])
            check(rc == 1 and "startup failed" in err.getvalue() and expected in err.getvalue(),
                  f"{name}: refused at startup (got {rc}, {err.getvalue()!r})")

    here, svc.HERE = svc.HERE, REPO_ROOT
    try:
        svc.load_ppg_delay()
        check(False, "a missing device.json is an error")
    except FileNotFoundError:
        check(True, "a missing device.json is an error")
    finally:
        svc.HERE = here


def test_wire_protocol():
    """Drives serve() exactly as src/ai/bp_worker.c does."""
    windows = [(k * STRIDE, k * STRIDE + WINDOW) for k in range(3)]
    good = [request_bytes(ECG[a:b], PPG[a:b], (b - 1) / FS) for a, b in windows]
    short = request_bytes(ECG[:1000], PPG[:1000], 40.0)

    # The service must stay framed across requests, including refused ones.
    out = io.StringIO()
    with contextlib.redirect_stderr(io.StringIO()):
        rc = make_service(**CUFF).serve(io.BytesIO(good[0] + short + good[1] + good[2]), out)
    lines = out.getvalue().splitlines()
    check(rc == 0, "service exits cleanly at end of stream")
    check(len(lines) == 4, f"one reply per request (got {lines})")
    check([line.split()[0] == "ERR" for line in lines] == [True, True, False, False],
          f"anchor, refusal, two estimates (got {lines})")

    # A gateway from another version is told so, and nothing after it is read.
    old = np.uint32(1250).tobytes() + np.zeros(2500).tobytes()
    for name, data in (("previous format", old), ("foreign tag", request_bytes(ECG[:10], PPG[:10], 0.0, b"XXXX"))):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = make_service(**CUFF).serve(io.BytesIO(data + good[0]), out)
        check(rc == 1 and out.getvalue().count("\n") == 1 and "scripts/build.sh" in err.getvalue(),
              f"{name}: refused with the fix (got {rc}, {out.getvalue()!r})")


def test_threads_give_the_same_numbers():
    with env(BP_THREADS=None):
        check(svc.load_threads() == 1, "BP_THREADS unset means 1 thread")
    one, _ = run(make_service(**CUFF))
    two, _ = run(make_service(BP_THREADS="2", **CUFF))
    check(one == two, f"2 threads give the same answers as 1 ({one} vs {two})")


def main():
    tests = [
        test_service_runs_as_a_subprocess,
        test_gateway_constants_fit_the_model,
        test_front_end_matches_the_training_side,
        test_requests_give_what_a_continuous_stream_gives,
        test_estimates_follow_the_cuff,
        test_no_cuff_means_no_number,
        test_no_ecg_means_no_number,
        test_cuff_age,
        test_calibration_needs_a_good_window_in_time,
        test_bad_signals_are_refused_not_guessed,
        test_upside_down_ppg_names_the_fix,
        test_impossible_output_is_not_reported,
        test_configuration_mistakes_stop_the_service,
        test_wire_protocol,
        test_threads_give_the_same_numbers,
    ]

    for test in tests:
        print(f"  {test.__name__}", flush=True)
        test()

    if FAILURES:
        print(f"FAIL bp_model ({len(FAILURES)}/{CHECKS[0]} checks failed)")
        return 1

    print(f"PASS bp_model ({CHECKS[0]} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
