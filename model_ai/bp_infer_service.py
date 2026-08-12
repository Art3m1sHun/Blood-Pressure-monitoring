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

Run standalone (reads one window from a file, or self-tests with --selftest):
    python bp_infer_service.py --selftest
"""

import os
import struct
import sys

import numpy as np

# Importable both as a script (`python model_ai/bp_infer_service.py`) and from
# the test suite, which runs with a different working directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from board_infer_example import CalibResidualBPPredictor  # noqa: E402

# Guard against dividing by a near-zero feature standard deviation when
# z-scoring; the smallest value shipped in preprocessing_stats.npz is ~7e-6,
# small enough that a degenerate window could blow a feature up to ~1e5 sigma.
FEAT_STD_FLOOR = 1e-6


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


class BPInferenceService:
    def __init__(self, export_dir=None):
        if export_dir is None:
            export_dir = os.path.dirname(os.path.abspath(__file__))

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
        self.expected_len = self.predictor.expected_len

    def predict_window(self, ecg, ppg):
        """Returns the response line (without newline) for one window."""
        try:
            result = self.predictor.predict(
                ecg,
                ppg,
                has_calib=self.has_calib,
                calib_sbp=self.calib_sbp,
                calib_dbp=self.calib_dbp,
            )
        except ValueError as exc:
            # Bad window (flat signal, NaN, wrong length): report and keep
            # serving.  A single unusable window must not kill acquisition.
            return "ERR " + str(exc).replace("\n", " ")

        status = "calibrated" if result["has_calib"] else "population"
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
    except Exception as exc:  # startup failure: tell the gateway, then exit
        sys.stdout.write(f"ERR startup: {exc}\n")
        sys.stdout.flush()
        return 1

    return service.serve()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
