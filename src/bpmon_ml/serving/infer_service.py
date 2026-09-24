"""Long-running blood-pressure inference service driven over stdin/stdout.

The C gateway forks this once and streams 10 s ECG+PPG windows to it, so the
two ONNX sessions and the SciPy filter design are paid for exactly once
instead of per estimate.

Wire format (peer: src/gateway/bp_worker.c)
    request   uint32 little-endian sample count N,
              then N float64 ECG, then N float64 PPG -- RAW, unfiltered.
    response  one text line, terminated by '\\n':
                  "<sbp> <dbp> <status> <sqi> <sqi_ecg> <sqi_ppg>"
                                            accepted window, estimate made
                  "REJ <sqi> <sqi_ecg> <sqi_ppg> <reason>"
                                            signal quality too low; the
                                            model was NOT run
                  "ERR <message>"           unusable window (wrong length,
                                            NaN, flat) or other failure

`status` is "calibrated" when a personal cuff reference was supplied, else
"population" (see the calibration note below). The SQI fields are in [0, 1],
accepted at >= 0.5; sqi_ecg is "nan" for a model that does not use ECG. See
bpmon_ml/preprocessing/quality.py.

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

from bpmon_ml.models.calib_residual import CalibResidualBPPredictor  # noqa: E402
from bpmon_ml.preprocessing.filters import preprocess_signals  # noqa: E402
from bpmon_ml.preprocessing.quality import assess_window  # noqa: E402

# Guard against dividing by a near-zero feature standard deviation when
# z-scoring; the smallest value shipped in preprocessing_stats.npz is ~7e-6,
# small enough that a degenerate window could blow a feature up to ~1e5 sigma.
FEAT_STD_FLOOR = 1e-6

# The signal quality index (why it exists, the 2026-08-13 dead-lead case, and
# how each threshold was measured) lives in bpmon_ml/preprocessing/quality.py.


def _fmt_sqi(x):
    return "nan" if not np.isfinite(x) else f"{x:.3f}"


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
        self.patient = load_patient_info() if self.predictor.uses_demographics else None
        self.expected_len = self.predictor.expected_len
        self.last_quality_reason = ""

    def predict_window(self, ecg, ppg):
        """Returns the response line (without newline) for one window."""
        use_ecg = self.predictor.mode != "ppg_only"
        try:
            # Unusable input (wrong length, NaN, flat) is an ERR, as before;
            # the ECG of a PPG-only model is never read, so never checked.
            ppg = self.predictor._check_raw_signal(ppg, "PPG")
            if use_ecg:
                ecg = self.predictor._check_raw_signal(ecg, "ECG")
        except ValueError as exc:
            # A single unusable window must not kill acquisition.
            return "ERR " + str(exc).replace("\n", " ")

        # Same band-pass the predictor applies internally, so the verdict
        # describes the signals the model would see. ECG is filtered even
        # for the PPG-only model (the wire always carries it); it is not
        # assessed there, so a dead lead cannot block that model.
        ecg_f, ppg_f = preprocess_signals(
            ecg if use_ecg else ppg, ppg, self.predictor.fs)
        q = assess_window(ecg, ppg, ecg_f, ppg_f, self.predictor.fs,
                          use_ecg=use_ecg)
        self._report_quality(q.reason)
        sqi = f"{_fmt_sqi(q.sqi)} {_fmt_sqi(q.sqi_ecg)} {_fmt_sqi(q.sqi_ppg)}"

        if not q.accepted:
            # Rejected BEFORE the model runs: no number exists, so none can
            # be mistaken for a measurement.
            return f"REJ {sqi} {q.reason}".replace("\n", " ")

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
            return "ERR " + str(exc).replace("\n", " ")

        status = "calibrated" if result["has_calib"] else "population"
        return f"{result['sbp']:.1f} {result['dbp']:.1f} {status} {sqi}"

    def _report_quality(self, reason):
        # Only on a change, so a persistently bad lead does not scroll the
        # operator's terminal every two seconds.
        if reason:
            if reason != self.last_quality_reason:
                print(f"signal quality: {reason}", file=sys.stderr, flush=True)
        elif self.last_quality_reason:
            print("signal quality: recovered", file=sys.stderr, flush=True)
        self.last_quality_reason = reason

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
    phase = np.mod(1.2 * t, 1.0)
    # R spike and a skewed pulse: a plain sinusoid is (rightly) rejected by
    # the quality index as having no QRS and no pulse shape.
    ecg = np.exp(-((phase - 0.2) ** 2) / 2e-4) + 0.02 * np.random.randn(n)
    ppg = (np.exp(-((phase - 0.45) ** 2) / 6e-3)
           + 0.3 * np.exp(-((phase - 0.65) ** 2) / 1e-2) + 0.02 * np.random.randn(n))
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
