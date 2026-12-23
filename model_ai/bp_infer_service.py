"""Long-running blood-pressure inference service driven over stdin/stdout.

The C gateway forks this once and sends it one stretch of raw signal every
10 s, so the ONNX sessions are loaded once instead of per estimate.

The model package is copied unmodified from the training side: the ONNX files,
their config and intervals.json, plus preprocess.py, sqi.py, rpeak_channel.py,
runtime.py, stream.py and device.json.  This file only adapts it to the
gateway; do not edit the others.

Wire format, little-endian (peer: src/ai/bp_worker.c)
    request   b"BPW2", uint32 sample count N, float64 time of the last sample
              (CLOCK_MONOTONIC seconds), then N float64 ECG, then N float64 PPG
              -- RAW volts, unfiltered, contiguous at 125 Hz.
    response  one text line, terminated by '\\n':
                  "<sbp> <dbp> <sbp_pm> <dbp_pm> <status>"   on success
                  "ERR <message>"            when no estimate is produced
              *_pm are the half-widths of the model's 90 % interval, in mmHg.

One request, one scored window
    A request is self-contained.  From its end backwards it holds 1 s of
    look-ahead, the 10 s window that is scored, and 10 s of past context (the
    look-ahead and the context only feed the zero-phase filters).  It also needs
    a little more PPG history, because this sensor's PPG has to be delayed by
    device.json's ppg_delay_s to line up with the ECG as in the training data.
    Only the cuff anchor is carried from one request to the next, so a dropped
    window or a gap cannot splice two stretches of signal together.

`status` is "calibrated"; "_lowq" is appended when the model package itself
warns about the estimate (the cuff reading is more than 30 min old).

Windows whose ECG or PPG fails the quality check (sqi.py) get no number at all:
"ERR low signal quality: <failed checks> [<measured values>]".

Calibration
    The model predicts a change from one real cuff reading, supplied via
        BP_CALIB_SBP=118  BP_CALIB_DBP=76
    and assumed to have been taken when the service was launched.  The first
    usable window within 2 min of that moment becomes the anchor; estimates
    start with the window after it and stop 240 min later.  Without a cuff
    reading there is no estimate: this model has no population mode.

Environment
    BP_MODEL_DIR    directory holding the model files (default: this one)
    BP_PPG_INVERT   "1" to flip a sensor whose systolic peak points down
    BP_THREADS      onnxruntime intra-op threads (default 1)

Run standalone:
    python bp_infer_service.py --selftest
"""

import glob
import os
import struct
import sys
import threading
import time

# Taken before the slow imports below: the cuff was read just before launch.
LAUNCHED = time.monotonic()

HERE = os.path.dirname(os.path.abspath(__file__))

# Importable both as a script (`python model_ai/bp_infer_service.py`) and from
# the test suite, which runs with a different working directory.
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402


def _preload_onnxruntime():
    """Overlaps the two big imports, which mostly wait for the SD card.

    A failure is ignored here because runtime.py imports onnxruntime again and
    reports it where the operator can see it."""
    try:
        import onnxruntime  # noqa: F401
    except Exception:
        pass


threading.Thread(target=_preload_onnxruntime, daemon=True).start()

import preprocess as pp  # noqa: E402
import sqi  # noqa: E402
import stream  # noqa: E402

REQUEST = struct.Struct("<4sId")
REQUEST_TAG = b"BPW2"
MAX_SAMPLES = 1_000_000

# Samples the model package needs for one window, not counting the PPG delay.
NEED = stream.PAST + stream.WIN + stream.AHEAD

# The range the model package accepts for a cuff reading (stream.add_cuff).  An
# estimate outside it is a malfunction, not a blood pressure.
SBP_LIMITS = (50.0, 260.0)
DBP_LIMITS = (25.0, 160.0)


def _read_exactly(source, n):
    """Reads exactly n bytes, or returns None at end-of-stream."""
    chunks = []
    remaining = n
    while remaining > 0:
        chunk = source.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def load_calibration():
    """Reads the personal cuff reference from the environment.

    Returns (has_calib, sbp, dbp).  A malformed value is a hard error rather
    than being treated as "no cuff reading": the operator believes they gave one.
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

    sbp, dbp = float(raw_sbp), float(raw_dbp)
    if not (np.isfinite(sbp) and np.isfinite(dbp)) or sbp <= dbp:
        raise ValueError(f"calibration {sbp:g}/{dbp:g} is not a valid cuff reading")

    return True, sbp, dbp


def load_threads():
    """BP_THREADS: unset means 1, otherwise a positive integer; anything else is a hard error."""
    raw = os.environ.get("BP_THREADS", "").strip()
    if not raw:
        return 1
    if not raw.isdigit() or int(raw) < 1:
        raise ValueError(f"BP_THREADS must be a positive integer, got {raw!r}")
    return int(raw)


def find_model_dir():
    """Returns the model directory after checking it holds exactly one model.

    runtime.py takes the first file that matches each pattern.  With two model
    versions in the folder it could pair the encoder of one with the head of the
    other, and the numbers would still look plausible."""
    d = os.path.join(HERE, os.environ.get("BP_MODEL_DIR", "").strip())
    versions = set()

    for kind, ext in (("config", "json"), ("encoder", "onnx"), ("head", "onnx")):
        names = sorted(os.path.basename(f) for f in glob.glob(os.path.join(d, f"*{kind}*.{ext}")))
        if len(names) != 1:
            raise FileNotFoundError(f"{d} must hold exactly one *{kind}*.{ext}, "
                                    f"found {', '.join(names) or 'none'}")
        versions.add(names[0].rsplit(".", 1)[0].replace(kind, ""))

    if len(versions) != 1:
        raise ValueError(f"{d}: config, encoder and head are from different model versions")

    return d


def load_ppg_delay():
    """The PPG delay of this sensor, in seconds.

    stream.device_ppg_delay() answers 0 when device.json is missing, which here
    would shift PPG against ECG by almost half a second without a word."""
    if not os.path.isfile(os.path.join(HERE, "device.json")):
        raise FileNotFoundError("model_ai/device.json is missing: the PPG delay of this "
                                "sensor is unknown")
    return stream.device_ppg_delay()


class BPInferenceService:
    def __init__(self, t_cuff=LAUNCHED):
        if os.environ.get("BP_DEVICE_OFFSET", "").strip() not in ("", "0"):
            raise ValueError("BP_DEVICE_OFFSET was fitted for the previous model and does not "
                             "apply to this one; unset it")

        self.has_calib, sbp, dbp = load_calibration()
        self.model_dir = find_model_dir()
        self.threads = load_threads()
        self.ppg_delay_s = load_ppg_delay()
        self.delay = int(round(self.ppg_delay_s * pp.FS))
        self.invert = os.environ.get("BP_PPG_INVERT", "").strip() == "1"
        # Set by `./blood_pressure --serial`, where a second PPG travels in the ECG
        # slot.  It passes the ECG quality check, so nothing here would notice.
        self.no_ecg = os.environ.get("BP_NO_ECG", "").strip() not in ("", "0")

        # onnxruntime probes for GPUs at session creation and logs a warning on
        # headless boards where /sys/class/drm is absent.  Harmless, and it
        # lands in the operator's terminal, so keep it to errors only.
        import onnxruntime

        onnxruntime.set_default_logger_severity(3)

        # The delay is applied in predict_window(), from real samples; the
        # class's own delay line would pad each request instead.
        self.estimator = stream.StreamingBP(self.model_dir, threads=self.threads)
        self.anchored = False
        self.last_notice = ""

        if self.has_calib:
            self.estimator.add_cuff(sbp, dbp, t_cuff)

    def _notice(self, key, message=""):
        """stderr, only when `key` changes, so a persistent problem does not scroll."""
        if key != self.last_notice:
            if message:
                print(message, file=sys.stderr, flush=True)
            elif not self.last_notice.startswith("calib"):
                print("signal quality: recovered", file=sys.stderr, flush=True)
        self.last_notice = key

    def predict_window(self, ecg, ppg, t_end):
        """Returns the response line (without newline) for one request.

        t_end is when the last sample was taken, on the same clock as t_cuff.
        """
        ecg = np.asarray(ecg, dtype=np.float64)
        ppg = np.asarray(ppg, dtype=np.float64)
        n = ecg.size

        if n < NEED + self.delay or ppg.size != n:
            return (f"ERR need {NEED + self.delay} samples of ECG and PPG at {pp.FS} Hz, "
                    f"got {n} and {ppg.size}")
        if not np.isfinite(t_end):
            return "ERR the window carries no time"
        if self.no_ecg:
            reason = "no ECG from this sensor, recording only"
            self._notice("no-ecg", "no SBP/DBP: " + reason)
            return "ERR " + reason

        ecg = ecg[n - NEED:]
        ppg = ppg[n - NEED - self.delay:n - self.delay]
        if self.invert:
            ppg = -ppg

        self.estimator.reset(t_end - (NEED - 1) / pp.FS)
        (result,) = self.estimator.push(ecg, ppg)
        self.anchored = self.anchored or bool(self.estimator.anchors)

        if result["status"] == "bad_signal":
            return self._refuse_signal(result, ecg, ppg)
        if result["status"] != "ok":
            return self._refuse_calibration(result["status"])

        sbp, dbp = result["sbp"], result["dbp"]

        # Written so that NaN fails too.
        if not (SBP_LIMITS[0] <= sbp <= SBP_LIMITS[1]
                and DBP_LIMITS[0] <= dbp <= DBP_LIMITS[1] and dbp < sbp):
            self._notice("output", f"model warning: impossible output {sbp:.0f}/{dbp:.0f}, not shown")
            return f"ERR impossible model output {sbp:.0f}/{dbp:.0f}"

        status = "calibrated"
        if result["warnings"]:
            status += "_lowq"
            self._notice("warn", "model warning: " + "; ".join(result["warnings"]))
        else:
            self._notice("")

        return (f"{sbp:.1f} {dbp:.1f} {result['sbp_hi'] - sbp:.1f} "
                f"{result['dbp_hi'] - dbp:.1f} {status}")

    def _refuse_signal(self, result, ecg, ppg):
        reasons = ", ".join(result["reasons"])
        message = "signal quality: " + reasons
        # The only warning a refused window carries: PPG upside down, 3 in a row.
        if result["warnings"]:
            message += f" ({'; '.join(result['warnings'])}; or set BP_PPG_INVERT=1)"
        self._notice(reasons, message)

        # The measured values show whether a window failed narrowly or not at
        # all; push() keeps them to itself, and a refused window is rare enough
        # to measure twice.
        _, values = sqi.assess(ecg, ppg, stream.AHEAD)
        detail = " ".join(f"{k}={v:.2f}" for k, v in values.items())
        return f"ERR low signal quality: {reasons}" + (f" [{detail}]" if detail else "")

    def _refuse_calibration(self, status):
        """The signal is good but there is no usable cuff anchor for this window."""
        if not self.has_calib:
            reason = "no cuff reading; restart with --calib SBP/DBP"
            self._notice("calib-none", "calibration: " + reason)
            return "ERR " + reason

        if status == "cuff_expired" or (self.anchored and not self.estimator.anchors):
            reason = "calibration failed: cuff reading over 240 min old; restart with a fresh one"
            self._notice("calib-expired", reason)
            return "ERR " + reason

        if self.estimator.anchors:
            # Anchored by this very window; it applies from the next one.
            self._notice("calib-done", "calibration: anchor set")
            return "ERR calibrating: anchor set, the next window gives an estimate"

        if self.estimator.pending:
            self._notice("calib", "calibration: waiting for a usable window near the cuff reading")
            return "ERR calibrating: no usable window near the cuff reading yet"

        reason = ("calibration failed: no usable window within "
                  f"{stream.MAX_ANCHOR_GAP_S / 60:g} min of the cuff reading; "
                  "restart with a fresh one")
        self._notice("calib-failed", reason)
        return "ERR " + reason

    def serve(self, stdin=None, stdout=None):
        stdin = stdin if stdin is not None else sys.stdin.buffer
        stdout = stdout if stdout is not None else sys.stdout

        while True:
            header = _read_exactly(stdin, REQUEST.size)
            if header is None:
                return 0

            tag, n, t_end = REQUEST.unpack(header)
            if tag != REQUEST_TAG or not 0 < n <= MAX_SAMPLES:
                # Out of step for good: nothing after this can be trusted.
                reason = ("request not understood; bin/gateway and model_ai/ are from "
                          "different versions, run scripts/build.sh")
                print("bp_infer_service: " + reason, file=sys.stderr, flush=True)
                stdout.write(f"ERR {reason}\n")
                stdout.flush()
                return 1

            payload = _read_exactly(stdin, n * 8 * 2)
            if payload is None:
                return 1

            samples = np.frombuffer(payload, dtype="<f8")

            try:
                line = self.predict_window(samples[:n], samples[n:], t_end)
            except Exception as exc:
                # A single unusable window must not kill acquisition, and the
                # reply must still be exactly one line to keep the stream in sync.
                line = "ERR " + f"{type(exc).__name__}: {exc}".replace("\n", " ")

            stdout.write(line + "\n")
            stdout.flush()


def synthetic(seconds, seed=0):
    """ECG-like spikes and a PPG-like pulse at 75 beats/min plus a little noise.

    The same generator as the model package's own selftest.py, so its reference
    values (tests/python/selftest_ref.npz) apply to it."""
    rng = np.random.default_rng(seed)
    t = np.arange(seconds * pp.FS) / pp.FS
    phase = (t * 1.25) % 1.0
    ecg = np.exp(-((phase - 0.1) / 0.015) ** 2) + 0.01 * rng.standard_normal(len(t))
    ppg = (np.exp(-((phase - 0.4) / 0.1) ** 2) + 0.3 * np.exp(-((phase - 0.65) / 0.1) ** 2)
           + 0.01 * rng.standard_normal(len(t)))
    return ecg, ppg


def _selftest():
    os.environ.setdefault("BP_CALIB_SBP", "118")
    os.environ.setdefault("BP_CALIB_DBP", "76")
    service = BPInferenceService(t_cuff=0.0)
    ecg, ppg = synthetic(72)
    for end in range(22 * pp.FS, len(ecg) + 1, stream.WIN):
        start = end - 22 * pp.FS
        print(service.predict_window(ecg[start:end], ppg[start:end], (end - 1) / pp.FS))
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
        # BP_CALIB_SBP, a missing model file) instead of "Broken pipe".
        sys.stderr.write(f"bp_infer_service: startup failed: {exc}\n")
        sys.stderr.flush()
        sys.stdout.write(f"ERR startup: {exc}\n")
        sys.stdout.flush()
        return 1

    model = os.path.basename(glob.glob(os.path.join(service.model_dir, "*encoder*.onnx"))[0])
    print(f"bp_infer_service: model {model}, PPG delay {service.ppg_delay_s:g} s, "
          f"threads {service.threads}",
          file=sys.stderr, flush=True)
    return service.serve()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
