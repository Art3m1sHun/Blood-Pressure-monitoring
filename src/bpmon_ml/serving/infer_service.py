"""Long-running blood-pressure inference service driven over stdin/stdout.

The C gateway forks this once and streams 10 s ECG+PPG windows to it, so the
two ONNX sessions and the SciPy filter design are paid for exactly once
instead of per estimate.

Wire format (peer: src/gateway/bp_worker.c)
    request   uint32 little-endian sample count N,
              then N float64 ECG, then N float64 PPG -- RAW, unfiltered.
    response  one text line, terminated by '\\n':
                  "<sbp> <dbp> <status>"    on success
                  "ERR <message>"           on a rejected window

`status` is "calibrated" when a personal cuff reference was supplied, else
"population" (see the calibration note below).

Calibration
    The model predicts a *delta* against a reference point, so it needs one
    real cuff measurement per user.  Supply it via the environment:
        BP_CALIB_SBP=118  BP_CALIB_DBP=76
    Without it the service falls back to the training-population mean, which
    is materially less accurate -- see report.txt.

Model selection
    models/ holds one subdirectory per trained model (each its own pair of
    .onnx files + feature_order.json + preprocessing_stats.npz). Pick one
    with:
        BP_MODEL_DIR=PPG-model            (relative to models/), or
        BP_MODEL_DIR=/abs/path/to/a/dir   (absolute)
    Defaults to DEFAULT_MODEL_SUBDIR below. CalibResidualBPPredictor.__init__
    (calib_residual.py) rejects a directory whose feature_order.json
    does not match the feature set extract_handcrafted_for_sample() actually
    computes, so an unsupported model fails loudly at startup instead of
    quietly running the wrong feature pipeline.

Run standalone (reads one window from a file, or self-tests with --selftest):
    python infer_service.py --selftest
"""

import os
import struct
import sys

import numpy as np

# Run as a plain script by the gateway (bp_worker.c execs
# `python src/bpmon_ml/serving/infer_service.py`), so put src/ on the path
# rather than relying on `pip install -e .` in whatever env BP_PYTHON names.
_SRC_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SRC_DIR)

# Trained model directories live in <repo>/models/<model-dir>/.
MODELS_ROOT = os.path.join(os.path.dirname(_SRC_DIR), "models")

from bpmon_ml.models.calib_residual import (  # noqa: E402
    CalibResidualBPPredictor,
    compute_hr_from_peaks,
    detect_ppg_peaks,
    detect_rpeaks,
    preprocess_signals,
)

# Guard against dividing by a near-zero feature standard deviation when
# z-scoring; the smallest value shipped in preprocessing_stats.npz is ~7e-6,
# small enough that a degenerate window could blow a feature up to ~1e5 sigma.
FEAT_STD_FLOOR = 1e-6

# --- Signal quality gate ----------------------------------------------------
#
# detect_rpeaks() thresholds at mean + 0.5*std with no fallback. On a noisy or
# detached ECG lead it locks onto noise and P/T waves instead of the R wave,
# which does not produce NaN -- it produces a plausible-looking peak train.
# The PAT and HRV features are then simply wrong, the model still returns a
# confident number, and nothing anywhere says so.
#
# Observed on real hardware 2026-08-13: the ECG lead carried 82% of its power
# above 15 Hz and the two channels disagreed on heart rate by a factor of
# ~2.9 (ECG 139 bpm, PPG 48 bpm), yet the service happily reported 118-125/78.
#
# Both channels watch the same heart, so their rates must agree. When they do
# not, the estimate is reported with a "_lowq" status rather than suppressed:
# the operator decides, but is never left thinking a bad reading was a good one.

# Fractional disagreement between the two channel rates that we accept.
HR_AGREEMENT_TOLERANCE = 0.25

# Share of 0.5-40 Hz power above 15 Hz beyond which an ECG lead is noise, not
# signal. A clean lead puts most of its energy in the 4-15 Hz QRS band.
ECG_HF_POWER_LIMIT = 0.60


def _hf_power_fraction(x, fs, split_hz=15.0, lo_hz=0.5, hi_hz=40.0):
    """Fraction of in-band power sitting above split_hz."""
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()

    freqs = np.fft.rfftfreq(x.size, 1.0 / fs)
    power = np.abs(np.fft.rfft(x)) ** 2

    in_band = (freqs >= lo_hz) & (freqs <= hi_hz)
    total = power[in_band].sum()

    if total <= 0:
        return 1.0

    return float(power[in_band & (freqs > split_hz)].sum() / total)


def assess_signal_quality(ecg_f, ppg_f, fs):
    """Returns (ok, reason) for a pair of already band-passed signals."""
    hr_ecg = compute_hr_from_peaks(detect_rpeaks(ecg_f, fs), fs)
    hr_ppg = compute_hr_from_peaks(detect_ppg_peaks(ppg_f, fs), fs)

    if not np.isfinite(hr_ecg):
        return False, "no R-peaks detected (check ECG electrodes)"

    if not np.isfinite(hr_ppg):
        return False, "no PPG pulses detected (check the PPG sensor)"

    hf = _hf_power_fraction(ecg_f, fs)
    if hf > ECG_HF_POWER_LIMIT:
        return False, f"ECG is {100 * hf:.0f}% high-frequency noise (check the lead)"

    disagreement = abs(hr_ecg - hr_ppg) / max(hr_ppg, 1e-6)
    if disagreement > HR_AGREEMENT_TOLERANCE:
        return False, (
            f"ECG and PPG disagree on heart rate "
            f"({hr_ecg:.0f} vs {hr_ppg:.0f} bpm)"
        )

    return True, ""


def assess_ppg_only_signal_quality(ppg_f, fs):
    """Same idea as assess_signal_quality, but for models/PPG-model: no ECG
    is used by that model, so requiring working ECG electrodes to pass this
    gate would defeat the point of a PPG-only model. Checks PPG pulses only.
    """
    hr_ppg = compute_hr_from_peaks(detect_ppg_peaks(ppg_f, fs), fs)

    if not np.isfinite(hr_ppg):
        return False, "no PPG pulses detected (check the PPG sensor)"

    return True, ""


def _read_exactly(stream, n):
    """Reads exactly n bytes, or returns None at clean end-of-stream."""
    chunks = []
    remaining = n
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def load_calibration():
    """Reads the personal cuff reference from the environment.

    Returns (has_calib, sbp, dbp).  A malformed value is a hard error rather
    than a silent fallback: quietly reverting to population mode would make
    every downstream reading wrong in a way nobody would notice.
    """
    raw_sbp = os.environ.get("BP_CALIB_SBP", "").strip()
    raw_dbp = os.environ.get("BP_CALIB_DBP", "").strip()

    if not raw_sbp and not raw_dbp:
        return False, None, None

    if not raw_sbp or not raw_dbp:
        raise ValueError(
            "BP_CALIB_SBP and BP_CALIB_DBP must be set together "
            f"(got SBP={raw_sbp!r}, DBP={raw_dbp!r})"
        )

    return True, float(raw_sbp), float(raw_dbp)


def load_patient_info():
    """Reads optional patient demographics from the environment, for the
    PPG-only model (models/PPG-model) only -- see
    calib_residual.py's extract_demographic_features(). Unlike
    load_calibration(), each field is independent: this is optional context
    (age_z/bmi_z/etc. fall back to 0.0, i.e. the population mean, when
    missing -- see extract_demographic_features), never a hard requirement,
    matching bpmon_gui.core.parse_patient_info()'s own "never blocks
    acquisition" rule for the same fields on the GUI side.

    Returns a dict (possibly with some/all values None) -- never raises.
    """
    def optional_float(name):
        raw = os.environ.get(name, "").strip()
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    gender = os.environ.get("BP_PATIENT_GENDER", "").strip() or None

    return {
        "age": optional_float("BP_PATIENT_AGE"),
        "height_cm": optional_float("BP_PATIENT_HEIGHT"),
        "weight_kg": optional_float("BP_PATIENT_WEIGHT"),
        "gender": gender,
    }


# Model directory used when BP_MODEL_DIR is unset, relative to models/.
DEFAULT_MODEL_SUBDIR = "PPG-ECG-model"
MODEL_DIR_ENV = "BP_MODEL_DIR"


def resolve_model_dir(export_dir=None):
    """Directory CalibResidualBPPredictor should load from.

    Precedence: an explicit `export_dir` argument, then BP_MODEL_DIR, then
    DEFAULT_MODEL_SUBDIR. A relative BP_MODEL_DIR is resolved against
    models/ at the repo root, not the process's cwd, so it works
    the same whether the gateway is started from the repo root (the normal
    case) or elsewhere.
    """

    base_dir = MODELS_ROOT

    if export_dir is not None:
        return export_dir

    configured = os.environ.get(MODEL_DIR_ENV, "").strip()
    if not configured:
        return os.path.join(base_dir, DEFAULT_MODEL_SUBDIR)

    return configured if os.path.isabs(configured) else os.path.join(base_dir, configured)


class BPInferenceService:
    def __init__(self, export_dir=None):
        export_dir = resolve_model_dir(export_dir)

        # onnxruntime probes for GPUs at session creation and logs a warning
        # on headless boards where /sys/class/drm is absent.  It is harmless
        # and lands in the operator's terminal, so quiet it to errors only.
        try:
            import onnxruntime as ort

            ort.set_default_logger_severity(3)
        except Exception:
            pass

        self.predictor = CalibResidualBPPredictor(export_dir)

        # See FEAT_STD_FLOOR above.  Applied once at load time.
        self.predictor.feat_std = np.maximum(
            self.predictor.feat_std, FEAT_STD_FLOOR
        ).astype(np.float32)

        self.has_calib, self.calib_sbp, self.calib_dbp = load_calibration()
        self.patient = load_patient_info() if self.predictor.mode == "ppg_only" else None
        self.expected_len = self.predictor.expected_len
        self.last_quality_reason = ""

    def predict_window(self, ecg, ppg):
        """Returns the response line (without newline) for one window."""
        try:
            result = self.predictor.predict(
                ecg,
                ppg,
                has_calib=self.has_calib,
                calib_sbp=self.calib_sbp,
                calib_dbp=self.calib_dbp,
                patient=self.patient,
            )
        except ValueError as exc:
            # Bad window (flat signal, NaN, wrong length): report and keep
            # serving.  A single unusable window must not kill acquisition.
            return "ERR " + str(exc).replace("\n", " ")

        status = "calibrated" if result["has_calib"] else "population"
        if self.predictor.mode == "ppg_only":
            # See calib_residual.py's module comment: 17 of this
            # model's 59 features are best-effort formulas not verified
            # against its training pipeline. Every reading it produces
            # carries that caveat -- never just a plain "calibrated".
            status += "_unverified"

        # Same band-pass the predictor applied internally, so the quality
        # verdict describes the signals the model actually saw.
        ecg_f, ppg_f = preprocess_signals(ecg, ppg, self.predictor.fs)
        if self.predictor.mode == "ppg_only":
            # This model never looks at ECG -- requiring working ECG
            # electrodes to pass the gate would defeat the point of a
            # PPG-only model.
            ok, reason = assess_ppg_only_signal_quality(ppg_f, self.predictor.fs)
        else:
            ok, reason = assess_signal_quality(ecg_f, ppg_f, self.predictor.fs)

        if not ok:
            status += "_lowq"

            # Only on a change, so a persistently bad lead does not scroll the
            # operator's terminal every two seconds.
            if reason != self.last_quality_reason:
                print(f"signal quality: {reason}", file=sys.stderr, flush=True)

            self.last_quality_reason = reason
        else:
            if self.last_quality_reason:
                print("signal quality: recovered", file=sys.stderr, flush=True)
            self.last_quality_reason = ""

        return f"{result['sbp']:.1f} {result['dbp']:.1f} {status}"

    def serve(self, stdin=None, stdout=None):
        stdin = stdin if stdin is not None else sys.stdin.buffer
        stdout = stdout if stdout is not None else sys.stdout

        while True:
            header = _read_exactly(stdin, 4)
            if header is None:
                return 0

            (n,) = struct.unpack("<I", header)
            if n == 0 or n > 1_000_000:
                stdout.write(f"ERR invalid sample count {n}\n")
                stdout.flush()
                return 1

            payload = _read_exactly(stdin, n * 8 * 2)
            if payload is None:
                return 1

            samples = np.frombuffer(payload, dtype="<f8")
            ecg = samples[:n]
            ppg = samples[n:]

            stdout.write(self.predict_window(ecg, ppg) + "\n")
            stdout.flush()


def _selftest():
    service = BPInferenceService()
    n = service.expected_len
    fs = service.predictor.fs
    t = np.arange(n) / fs
    ecg = np.sin(2 * np.pi * 1.2 * t) + 0.05 * np.random.randn(n)
    ppg = np.sin(2 * np.pi * 1.2 * t - 0.3) + 0.05 * np.random.randn(n)
    print(service.predict_window(ecg, ppg))
    return 0


def main(argv):
    if "--selftest" in argv:
        return _selftest()

    try:
        service = BPInferenceService()
    except Exception as exc:
        # stderr, not just stdout: the gateway writes a full window before it
        # ever reads, so a service that died in __init__ is gone by then and
        # the write fails with EPIPE -- the response pipe is never read and
        # this line would go nowhere. stderr is inherited from the gateway, so
        # the operator sees the actual cause (missing onnxruntime, a bad
        # BP_CALIB_SBP, mismatched stats file) instead of "Broken pipe".
        sys.stderr.write(f"bp_infer_service: startup failed: {exc}\n")
        sys.stderr.flush()
        sys.stdout.write(f"ERR startup: {exc}\n")
        sys.stdout.flush()
        return 1

    return service.serve()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
