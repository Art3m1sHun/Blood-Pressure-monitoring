"""Verifies the ONNX blood-pressure model and the service that wraps it.

Run directly (no pytest needed):
    python tests/python/test_bp_model.py
or through CTest:
    ctest -R python
"""

import os
import struct
import subprocess
import sys
import io

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(REPO_ROOT, "models")
SRC_DIR = os.path.join(REPO_ROOT, "src")
SERVICE = os.path.join(SRC_DIR, "bpmon_ml", "serving", "infer_service.py")

sys.path.insert(0, SRC_DIR)

from bpmon_ml.preprocessing.quality import (  # noqa: E402
    SQI_ACCEPT,
    assess_signal_quality,
    assess_window,
    rail_fraction,
)
from bpmon_ml.serving.infer_service import (  # noqa: E402
    BPInferenceService,
    load_calibration,
)

FAILURES = []
CHECKS = [0]


def check(cond, what):
    CHECKS[0] += 1
    if not cond:
        FAILURES.append(what)
        print(f"    FAIL {what}")


def synthetic_window(fs, n, bpm=72.0, pat_s=0.22):
    """ECG + PPG with a realistic pulse arrival delay between them."""
    t = np.arange(n) / fs
    period = 60.0 / bpm
    phase = np.mod(t / period, 1.0)
    ppg_phase = np.mod((t - pat_s) / period, 1.0)

    def bump(p, centre, width):
        return np.exp(-((p - centre) ** 2) / (2 * width**2))

    rng = np.random.default_rng(1234)
    ecg = bump(phase, 0.17, 0.010) - 0.18 * bump(phase, 0.20, 0.014)
    ecg = ecg + 0.28 * bump(phase, 0.40, 0.045) + 0.01 * rng.standard_normal(n)
    ppg = bump(ppg_phase, 0.18, 0.055) + 0.32 * bump(ppg_phase, 0.38, 0.070)
    ppg = ppg + 0.01 * rng.standard_normal(n)

    # DC offset the band-pass has to remove, as a real AFE would present.
    return ecg + 1.62, ppg + 1.62


# ---------------------------------------------------------------------------


def test_model_assets_are_consistent():
    service = BPInferenceService()
    p = service.predictor

    check(p.mode == "ecg_ppg_demo", f"default model is ECG+PPG with demographics (got {p.mode})")
    check(p.n_feature == 90, "feature_order.json declares 90 features (83 signal + 7 demographic)")
    check(len(p.feature_names) == p.n_feature, "feature name count matches n_feature")
    check(len(p.signal_feature_names) == 83 and len(p.demo_feature_names) == 7,
          "83 signal + 7 demographic feature names")
    for vec in (p.feat_med, p.feat_mu, p.feat_std):
        check(vec.shape[0] == len(p.signal_feature_names), "stats vectors cover the signal features")

    # The C side hard-codes these in include/bpmon/config.h; a mismatch would
    # make every window the gateway sends the wrong length.
    check(p.fs == 125.0, "model sample rate is 125 Hz (matches BP_FS_HZ)")
    check(p.window_seconds == 10.0, "model window is 10 s (matches BP_WINDOW_SECONDS)")
    check(p.expected_len == 1250, "window is 1250 samples (matches BP_WINDOW_SAMPLES)")

    # Guarded at load time; without the floor a near-zero std blows a feature
    # up to ~1e5 sigma.
    check(float(service.predictor.feat_std.min()) >= 1e-6, "feature std floor applied")


def test_prediction_is_physiologically_plausible():
    service = BPInferenceService()
    ecg, ppg = synthetic_window(service.predictor.fs, service.expected_len)

    line = service.predict_window(ecg, ppg)
    check(not line.startswith("ERR"), f"clean window accepted (got {line!r})")

    parts = line.split()
    check(len(parts) == 6, "response has sbp, dbp, status and three SQIs")

    if len(parts) == 6:
        sbp, dbp, status = float(parts[0]), float(parts[1]), parts[2]
        sqi = float(parts[3])
        check(SQI_ACCEPT <= sqi <= 1.0, f"accepted window has SQI >= 0.5 (got {sqi})")
        check(40.0 <= sbp <= 300.0, f"SBP in clamp range (got {sbp})")
        check(20.0 <= dbp <= 200.0, f"DBP in clamp range (got {dbp})")
        check(sbp > dbp, f"SBP above DBP (got {sbp}/{dbp})")
        check(status in ("calibrated", "population"), f"known status (got {status})")


def test_prediction_is_deterministic():
    service = BPInferenceService()
    ecg, ppg = synthetic_window(service.predictor.fs, service.expected_len)

    first = service.predict_window(ecg, ppg)
    second = service.predict_window(ecg, ppg)

    check(first == second, "same window gives the same estimate")


def test_bad_windows_are_rejected_not_guessed():
    service = BPInferenceService()
    n = service.expected_len

    short = np.ones(n - 1)
    check(
        service.predict_window(short, short).startswith("ERR"),
        "wrong-length window rejected",
    )

    flat = np.full(n, 1.62)
    check(
        service.predict_window(flat, flat).startswith("ERR"),
        "flat (disconnected electrode) window rejected",
    )

    nan = np.full(n, np.nan)
    check(
        service.predict_window(nan, nan).startswith("ERR"),
        "NaN window rejected",
    )

    # And a rejection must not poison the session.
    ecg, ppg = synthetic_window(service.predictor.fs, n)
    check(
        not service.predict_window(ecg, ppg).startswith("ERR"),
        "service still serves after a rejected window",
    )


def test_calibration_shifts_the_result():
    """The model predicts a delta, so the calibration point must move the
    output one-for-one. If it did not, the calibration input would be
    decorative and every reading would be a population guess."""
    service = BPInferenceService()
    ecg, ppg = synthetic_window(service.predictor.fs, service.expected_len)

    service.has_calib = False
    base = service.predict_window(ecg, ppg).split()

    service.has_calib = True
    service.calib_sbp = 140.0
    service.calib_dbp = 90.0
    calibrated = service.predict_window(ecg, ppg).split()

    check(base[2] == "population", "uncalibrated run reports population mode")
    check(calibrated[2] == "calibrated", "calibrated run reports calibrated mode")

    pop_mu_sbp = service.predictor.calib_sbp_mu
    expected_shift = 140.0 - pop_mu_sbp
    actual_shift = float(calibrated[0]) - float(base[0])

    check(
        abs(actual_shift - expected_shift) < 0.2,
        f"calibration shifts SBP by the offset (expected {expected_shift:.1f}, "
        f"got {actual_shift:.1f})",
    )


def test_calibration_input_is_validated():
    service = BPInferenceService()
    ecg, ppg = synthetic_window(service.predictor.fs, service.expected_len)

    service.has_calib = True

    # Swapped SBP/DBP -- a plausible typo that would bias every later reading.
    service.calib_sbp, service.calib_dbp = 76.0, 118.0
    check(
        service.predict_window(ecg, ppg).startswith("ERR"),
        "swapped calibration values rejected",
    )

    service.calib_sbp, service.calib_dbp = 1180.0, 76.0
    check(
        service.predict_window(ecg, ppg).startswith("ERR"),
        "out-of-range calibration rejected",
    )


def test_environment_calibration_parsing():
    saved = {k: os.environ.get(k) for k in ("BP_CALIB_SBP", "BP_CALIB_DBP")}
    try:
        os.environ.pop("BP_CALIB_SBP", None)
        os.environ.pop("BP_CALIB_DBP", None)
        check(load_calibration() == (False, None, None), "no env means population mode")

        os.environ["BP_CALIB_SBP"] = "118"
        os.environ["BP_CALIB_DBP"] = "76"
        check(load_calibration() == (True, 118.0, 76.0), "both env vars parsed")

        # Half-configured is a mistake, not a silent fallback.
        os.environ.pop("BP_CALIB_DBP")
        try:
            load_calibration()
            check(False, "half-set calibration raises")
        except ValueError:
            check(True, "half-set calibration raises")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_wire_protocol_round_trip():
    """Drives serve() exactly as src/ai/bp_worker.c does: uint32 count, then
    N float64 ECG, then N float64 PPG; expects one text line back."""
    service = BPInferenceService()
    n = service.expected_len
    ecg, ppg = synthetic_window(service.predictor.fs, n)

    request = (
        struct.pack("<I", n)
        + ecg.astype("<f8").tobytes()
        + ppg.astype("<f8").tobytes()
    )
    # Two windows back to back: the service must stay framed across requests.
    stdin = io.BytesIO(request + request)
    stdout = io.StringIO()

    rc = service.serve(stdin=stdin, stdout=stdout)
    check(rc == 0, "service exits cleanly at end of stream")

    lines = stdout.getvalue().strip().split("\n")
    check(len(lines) == 2, f"one response line per request (got {len(lines)})")
    check(all(len(l.split()) == 6 for l in lines), "each line is well formed")


def test_service_runs_as_a_subprocess():
    """The gateway forks this exact command line; make sure it works from a
    cold start, including asset loading."""
    n = 1250
    ecg, ppg = synthetic_window(125.0, n)
    request = (
        struct.pack("<I", n)
        + ecg.astype("<f8").tobytes()
        + ppg.astype("<f8").tobytes()
    )

    proc = subprocess.run(
        [sys.executable, SERVICE],
        input=request,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=REPO_ROOT,
        timeout=180,
    )

    out = proc.stdout.decode().strip()
    check(proc.returncode == 0, f"service exited 0 (got {proc.returncode})")
    check(
        len(out.split()) == 6 and not out.startswith(("ERR", "REJ")),
        f"subprocess produced an estimate (got {out!r})",
    )


def test_signal_quality_gate():
    """A noisy or detached ECG lead must be called out, not averaged over.

    Regression for the real-hardware failure of 2026-08-13: the ECG lead
    carried 82% of its power above 15 Hz and the channels disagreed on heart
    rate by ~2.9x, yet the service reported a confident 118-125/78.
    """
    service = BPInferenceService()
    fs = service.predictor.fs
    n = service.expected_len
    ecg, ppg = synthetic_window(fs, n)

    # Clean signals agree and pass.
    from bpmon_ml.serving.infer_service import preprocess_signals

    ecg_f, ppg_f = preprocess_signals(ecg, ppg, fs)
    ok, reason = assess_signal_quality(ecg_f, ppg_f, fs)
    check(ok, f"clean window passes the gate (reason: {reason})")

    # ECG replaced by broadband noise: mostly high-frequency, no real R wave.
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(n)
    noise_f, ppg_f = preprocess_signals(noise, ppg, fs)
    ok, reason = assess_signal_quality(noise_f, ppg_f, fs)
    check(not ok, "noisy ECG lead is rejected")

    # Two channels reporting different heart rates.
    fast_ecg, _ = synthetic_window(fs, n, bpm=150.0)
    _, slow_ppg = synthetic_window(fs, n, bpm=50.0)
    fast_f, slow_f = preprocess_signals(fast_ecg, slow_ppg, fs)
    ok, reason = assess_signal_quality(fast_f, slow_f, fs)
    check(not ok, "heart-rate disagreement between channels is rejected")
    check("heart rate" in reason or "noise" in reason,
          f"rejection explains itself (got {reason!r})")

    # And the window never reaches the model: no number, a reason instead.
    service.has_calib = False
    line = service.predict_window(noise, ppg)
    check(line.startswith("REJ "), f"noisy window is rejected before the model (got {line!r})")
    parts = line.split()
    check(float(parts[1]) < SQI_ACCEPT, f"rejected window has SQI < 0.5 (got {line!r})")
    check(len(parts) > 4, f"rejection carries a reason (got {line!r})")

    line = service.predict_window(ecg, ppg)
    check(not line.startswith(("REJ", "ERR")), f"clean window is estimated (got {line!r})")


def test_ppg_only_model_loads_and_predicts():
    """models/PPG-model used to be rejected outright at load time; confirm
    the extractor added for it (bpmon_ml.features.ppg_only /
    bpmon_ml.features.demographics) now loads and
    produces a finite prediction."""
    ppg_model_dir = os.path.join(MODEL_DIR, "PPG-model")
    service = BPInferenceService(export_dir=ppg_model_dir)
    check(service.predictor.mode == "ppg_only", "PPG-model loads in ppg_only mode")

    ecg, ppg = synthetic_window(service.predictor.fs, service.expected_len)
    line = service.predict_window(ecg, ppg)
    check(not line.startswith("ERR"), f"PPG-only window accepted (got {line!r})")

    parts = line.split()
    check(len(parts) == 6, f"PPG-only response has 6 fields (got {line!r})")
    check(parts[4] == "nan", f"PPG-only model reports no ECG SQI (got {line!r})")
    sbp, dbp, status = float(parts[0]), float(parts[1]), parts[2]
    check(np.isfinite(sbp) and np.isfinite(dbp), "PPG-only prediction is finite")
    check(40.0 <= sbp <= 300.0 and 20.0 <= dbp <= 200.0, "PPG-only prediction is physiologic")

    # Features now match the training code (FEATURE_PROVENANCE.md), so the
    # old "_unverified" tag must no longer be emitted.
    check("_unverified" not in status, f"PPG-only status is not tagged unverified (got {status!r})")


def test_default_model_uses_patient_demographics():
    """The deployed PPG-ECG model takes 7 demographic inputs. Patient info
    arriving via BP_PATIENT_* must reach it and change the estimate; a
    silently ignored patient would look fine and be wrong."""
    names = ("BP_PATIENT_AGE", "BP_PATIENT_HEIGHT", "BP_PATIENT_WEIGHT", "BP_PATIENT_GENDER")
    saved = {n: os.environ.pop(n, None) for n in names}
    try:
        bare = BPInferenceService()
        os.environ.update({"BP_PATIENT_AGE": "70", "BP_PATIENT_HEIGHT": "160",
                           "BP_PATIENT_WEIGHT": "90", "BP_PATIENT_GENDER": "Female"})
        with_patient = BPInferenceService()
    finally:
        for n, v in saved.items():
            os.environ.pop(n, None)
            if v is not None:
                os.environ[n] = v

    check(bare.predictor.uses_demographics, "default model declares demographic inputs")
    check(with_patient.patient == {"age": 70.0, "height_cm": 160.0, "weight_kg": 90.0,
                                   "gender": "Female"}, "BP_PATIENT_* parsed for the default model")
    ecg, ppg = synthetic_window(bare.predictor.fs, bare.expected_len)
    a, b = bare.predict_window(ecg, ppg), with_patient.predict_window(ecg, ppg)
    check(a != b, f"demographics change the default model's estimate ({a!r} vs {b!r})")


def test_pure_noise_is_rejected():
    """Noise on both channels used to pass the gate: the peak detectors find
    ~120-140 "beats"/min in noise on either channel, so the rates agreed and
    the model's confident number went out unflagged. Both models must now
    reject every noise window before estimating, and still pass a clean one."""
    rng = np.random.default_rng(2026)
    n = 1250

    def colored(alpha):
        f = np.fft.rfftfreq(n)
        s = rng.standard_normal(f.size) + 1j * rng.standard_normal(f.size)
        s[1:] /= f[1:] ** (alpha / 2)
        s[0] = 0
        x = np.fft.irfft(s, n)
        return 1.62 + 0.3 * x / np.std(x)

    for model in ("PPG-ECG-model", "PPG-model"):
        service = BPInferenceService(export_dir=os.path.join(MODEL_DIR, model))
        for kind, alpha in (("white", 0), ("pink", 1), ("brown", 2)):
            for _ in range(5):
                line = service.predict_window(colored(alpha), colored(alpha))
                check(line.startswith(("ERR", "REJ")),
                      f"{model}: {kind} noise is rejected (got {line!r})")
        ecg, ppg = synthetic_window(service.predictor.fs, service.expected_len)
        line = service.predict_window(ecg, ppg)
        check(not line.startswith(("ERR", "REJ")), f"{model}: clean window passes (got {line!r})")


def test_sqi_rejects_shape_and_saturation():
    """The sub-indices added with the SQI: each one must catch the defect it
    exists for on an otherwise clean window, and name it in the reason."""
    from bpmon_ml.preprocessing.filters import preprocess_signals

    fs, n = 125.0, 1250
    ecg, ppg = synthetic_window(fs, n)

    def verdict(e, p, use_ecg=True):
        ef, pf = preprocess_signals(e, p, fs)
        return assess_window(e, p, ef, pf, fs, use_ecg=use_ecg)

    clean = verdict(ecg, ppg)
    check(clean.accepted and clean.sqi >= SQI_ACCEPT, f"clean window accepted (sqi {clean.sqi:.2f})")
    check(0.0 <= clean.sqi <= 1.0, "SQI in [0, 1]")

    # Upside-down PPG: periodic, right rate, wrong morphology.
    r = verdict(ecg, 2 * 1.62 - ppg)
    check(not r.accepted and "skewness" in r.reason, f"inverted PPG rejected (got {r.reason!r})")

    # PPG clipped at the ADC rail: the top of every pulse sheared off.
    clipped = np.minimum(ppg, np.percentile(ppg, 70))
    check(rail_fraction(clipped) > 0.2, "clipping is measured")
    r = verdict(ecg, clipped)
    check(not r.accepted and "saturated" in r.reason, f"clipped PPG rejected (got {r.reason!r})")

    # A 1.2 Hz sinusoid on the ECG lead: periodic, but no QRS.
    t = np.arange(n) / fs
    sine = 1.62 + 0.5 * np.sin(2 * np.pi * 72 / 60 * t)
    r = verdict(sine, ppg)
    check(not r.accepted and "QRS" in r.reason, f"QRS-less ECG rejected (got {r.reason!r})")

    # The PPG-only path does not look at ECG at all.
    r = verdict(sine, ppg, use_ecg=False)
    check(r.accepted and not np.isfinite(r.sqi_ecg), "PPG-only ignores the ECG channel")


def test_legacy_unverified_readings_still_warn():
    """Sessions recorded before the PPG-only feature fix stored
    "*_unverified" statuses; those numbers came from wrong features and
    must stay flagged when the GUI reloads or exports them."""
    sys.path.insert(0, REPO_ROOT)
    from bpmon_gui.core import Estimate

    old = Estimate(1, "2026-09-10 22:00:59", 115.2, 60.5, "calibrated_unverified")
    check(not old.trustworthy, "legacy _unverified reading is not trustworthy")
    check(any("WRONG PPG-ONLY FEATURES" in w for w in old.warnings()),
          "legacy _unverified reading carries its warning")

    new = Estimate(2, "2026-09-25 10:00:00", 115.2, 60.5, "calibrated")
    check(new.trustworthy and not new.warnings(), "current calibrated reading has no warning")


def test_ppg_only_model_works_without_patient_info():
    """Patient demographics are optional context (see
    extract_demographic_features's has_age/has_body convention) -- missing
    entirely must not crash or be rejected, just fall back to has_age=0/
    has_body=0/gender=0.5."""
    ppg_model_dir = os.path.join(MODEL_DIR, "PPG-model")
    service = BPInferenceService(export_dir=ppg_model_dir)
    check(service.patient is None or all(v is None for v in service.patient.values()),
          "no BP_PATIENT_* env vars set -> empty patient info")

    ecg, ppg = synthetic_window(service.predictor.fs, service.expected_len)
    line = service.predict_window(ecg, ppg)
    check(not line.startswith("ERR"), f"PPG-only window with no patient info accepted (got {line!r})")


def test_ppg_only_signal_quality_gate_ignores_ecg():
    """The PPG-only model never looks at ECG, so a dead/noisy ECG lead must
    not block its estimates the way it would for the ECG+PPG model."""
    ppg_model_dir = os.path.join(MODEL_DIR, "PPG-model")
    service = BPInferenceService(export_dir=ppg_model_dir)

    _, ppg = synthetic_window(service.predictor.fs, service.expected_len)
    garbage_ecg = np.zeros_like(ppg)  # would fail the ECG+PPG model's R-peak check
    line = service.predict_window(garbage_ecg, ppg)
    check(not line.startswith("ERR"), f"PPG-only ignores a flat ECG channel (got {line!r})")
    check(not line.startswith("REJ"), f"flat ECG alone does not trip the PPG-only gate (got {line!r})")


def main():
    tests = [
        test_model_assets_are_consistent,
        test_prediction_is_physiologically_plausible,
        test_prediction_is_deterministic,
        test_bad_windows_are_rejected_not_guessed,
        test_calibration_shifts_the_result,
        test_calibration_input_is_validated,
        test_environment_calibration_parsing,
        test_signal_quality_gate,
        test_wire_protocol_round_trip,
        test_service_runs_as_a_subprocess,
        test_ppg_only_model_loads_and_predicts,
        test_legacy_unverified_readings_still_warn,
        test_pure_noise_is_rejected,
        test_sqi_rejects_shape_and_saturation,
        test_default_model_uses_patient_demographics,
        test_ppg_only_model_works_without_patient_info,
        test_ppg_only_signal_quality_gate_ignores_ecg,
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
