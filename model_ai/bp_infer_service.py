"""Long-running blood-pressure inference service driven over stdin/stdout.

The C gateway forks this once and streams 10 s windows to it, so the ONNX
sessions are loaded exactly once instead of per estimate.  The model itself
lives in bp_infer.py (BPEstimator); this file only adapts it to the gateway.

Wire format (peer: src/ai/bp_worker.c)
    request   uint32 little-endian sample count N,
              then N float64 ECG, then N float64 PPG -- RAW, unfiltered.
    response  one text line, terminated by '\\n':
                  "<sbp> <dbp> <status>"    on success
                  "ERR <message>"           when no estimate is produced

The model is PPG-only.  The ECG half of the request is accepted so the C side
and the protocol stay unchanged, and is ignored.

`status` is "calibrated" once a cuff anchor is active, else "population".
"_lowq" is appended when the estimate exists but should not be trusted
(cuff outside the model's training range, calibration older than 240 min).

Windows that fail the PPG quality gate get no number at all -- BPEstimator
does not predict on them -- so they come back as "ERR low PPG quality: ...".

Calibration
    The model is anchored to one real cuff reading, supplied via
        BP_CALIB_SBP=118  BP_CALIB_DBP=76
    and assumed to have been taken when the service starts.  The anchor is
    built from the first K_ANCHOR clean PPG windows within 2 min of that moment;
    until then calibrated sessions answer "ERR calibrating ...", not a
    population guess dressed up as a calibrated one.

Environment
    BP_MODEL_DIR    model directory (default: models/n130, or models/full
                    when the cuff SBP is above 130 -- n130 never saw it)
    BP_PPG_INVERT   "1" to flip a sensor whose systolic peak points down
    BP_DEVICE_OFFSET "1" to subtract <model>/device_offset.json from every
                    estimate (default off; fitted on only 2 people). The
                    startup line on stderr always says whether it is on.
    BP_THREADS      onnxruntime intra-op threads (default 1). 2 cuts the
                    encoder from ~35 to ~23 ms per window on a Pi 5; the
                    output is identical. More threads compete with the
                    gateway and sensor for the 4 cores.

Run standalone:
    python bp_infer_service.py --selftest
"""

import os
import struct
import sys
import time

import numpy as np

# Importable both as a script (`python model_ai/bp_infer_service.py`) and from
# the test suite, which runs with a different working directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bp_infer import (  # noqa: E402
    BLOCK, FS, K_ANCHOR, MAX_ANCHOR_GAP_S, SBP_MAX, SQI_TH, BPEstimator,
)

MODEL_DIR_ENV = "BP_MODEL_DIR"
DEFAULT_MODEL = "n130"
WIDE_MODEL = "full"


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

    sbp, dbp = float(raw_sbp), float(raw_dbp)
    if not (np.isfinite(sbp) and np.isfinite(dbp)) or sbp <= dbp:
        raise ValueError(f"calibration {sbp:g}/{dbp:g} is not a valid cuff reading")

    return True, sbp, dbp


def load_device_offset_flag():
    """BP_DEVICE_OFFSET: unset/"0" off, "1" on, anything else a hard error.

    A typo such as "yes" must not quietly leave the correction off."""
    raw = os.environ.get("BP_DEVICE_OFFSET", "").strip()
    if raw in ("", "0"):
        return False
    if raw == "1":
        return True
    raise ValueError(f"BP_DEVICE_OFFSET must be 0 or 1, got {raw!r}")


def load_threads():
    """BP_THREADS: unset means 1, otherwise a positive integer; anything else is a hard error."""
    raw = os.environ.get("BP_THREADS", "").strip()
    if not raw:
        return 1
    if not raw.isdigit() or int(raw) < 1:
        raise ValueError(f"BP_THREADS must be a positive integer, got {raw!r}")
    return int(raw)


def describe_offset(offset):
    """One line for the startup log, e.g. "ON (P3 SBP -7.25; P4 DBP +2.66)"."""
    if offset is None:
        return "OFF"
    # Stored as BP = BP_model - offset, so the applied correction is -offset.
    parts = [f"{mode} {name.upper()} {-value:+g}"
             for mode, values in offset.items()
             for name, value in values.items() if value]
    return "ON (" + ("; ".join(parts) or "all zero") + ")"


def choose_model_dir(calib_sbp):
    """Explicit BP_MODEL_DIR wins; otherwise pick the variant that covers the cuff."""
    explicit = os.environ.get(MODEL_DIR_ENV, "").strip()
    if explicit:
        return explicit

    if calib_sbp is not None and calib_sbp > SBP_MAX[DEFAULT_MODEL]:
        return os.path.join("models", WIDE_MODEL)

    return os.path.join("models", DEFAULT_MODEL)


def quality_reason(q):
    """Names the SQI criterion that failed, in the order BPEstimator checks them.

    Returns (criterion, message); the criterion is stable across windows so
    notices can be de-duplicated while the message carries the numbers."""
    lo, hi = SQI_TH["hr"]
    if q["skew"] <= SQI_TH["skew_min"]:
        return "skew", (f"PPG skew {q['skew']:.2f} <= 0, pulse looks inverted "
                "(check the sensor, or set BP_PPG_INVERT=1)")
    if q["tsqi"] < SQI_TH["tsqi_min"]:
        return "tsqi", f"PPG beats are irregular (tSQI {q['tsqi']:.2f} < {SQI_TH['tsqi_min']})"
    if q["snr"] < SQI_TH["snr_min"]:
        return "snr", f"PPG is mostly noise (SNR {q['snr']:.2f} < {SQI_TH['snr_min']})"
    if not lo <= q["hr_ppg"] <= hi:
        return "hr", f"PPG heart rate {q['hr_ppg']:.0f} bpm outside {lo}-{hi}"
    return "flat", "PPG window is flat"


class BPInferenceService:
    def __init__(self, model_dir=None, clock=time.monotonic):
        # onnxruntime probes for GPUs at session creation and logs a warning
        # on headless boards where /sys/class/drm is absent.  It is harmless
        # and lands in the operator's terminal, so quiet it to errors only.
        try:
            import onnxruntime as ort

            ort.set_default_logger_severity(3)
        except Exception:
            pass

        self.clock = clock
        self.has_calib, self.calib_sbp, self.calib_dbp = load_calibration()
        self.model_dir = model_dir or choose_model_dir(self.calib_sbp)
        self.device_offset = load_device_offset_flag()
        if self.device_offset:
            offset_file = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       self.model_dir, "device_offset.json")
            if not os.path.isfile(offset_file):
                raise FileNotFoundError(
                    f"BP_DEVICE_OFFSET=1 but {self.model_dir} has no device_offset.json")
        self.threads = load_threads()
        self.estimator = BPEstimator(self.model_dir, threads=self.threads,
                                     device_offset=self.device_offset)
        self.invert = os.environ.get("BP_PPG_INVERT", "").strip() == "1"
        self.expected_len = BLOCK
        self.fs = FS
        self.last_notice = ""

        if self.has_calib:
            # The cuff reading is taken just before the session starts.
            self.estimator.add_cuff(self.calib_sbp, self.calib_dbp, self.clock())

    def _notice(self, key, message=""):
        """stderr, only when `key` changes, so a persistent problem does not scroll."""
        if key != self.last_notice:
            if message:
                print(message, file=sys.stderr, flush=True)
            elif not self.last_notice.startswith("calib"):
                print("signal quality: recovered", file=sys.stderr, flush=True)
        self.last_notice = key

    def predict_window(self, ecg, ppg, t_end=None):
        """Returns the response line (without newline) for one window.

        t_end is when the window's last sample was taken, on the same clock as
        the calibration; it defaults to "now", which is when the gateway hands
        over a window it has just completed.
        """
        del ecg  # PPG-only model; see module docstring.
        ppg = np.asarray(ppg, dtype=np.float64)

        if ppg.size != BLOCK:
            return f"ERR expected {BLOCK} samples at {FS:g} Hz, got {ppg.size}"
        if not np.all(np.isfinite(ppg)):
            return "ERR PPG window contains NaN/Inf"

        if self.invert:
            ppg = -ppg

        t_end = self.clock() if t_end is None else t_end
        result = self.estimator.push_block(ppg, t_end - BLOCK / FS)

        if not result["sqi_ok"]:
            key, reason = quality_reason(result)
            reason = "low PPG quality: " + reason
            self._notice(key, "signal quality: " + reason)
            return "ERR " + reason

        if self.has_calib and result["mode"] != "P4":
            if self.estimator.pending:
                have = sum(1 for r in self.estimator.recent
                           if abs(r[0] - self.estimator.pending[-1]["t"]) <= MAX_ANCHOR_GAP_S)
                self._notice("calib", "calibration: collecting clean PPG windows near the cuff reading")
                return f"ERR calibrating: {have}/{K_ANCHOR} clean PPG windows near the cuff reading"
            if self.estimator.anchor is not None:
                # Anchored by this very window; it applies from the next one.
                self._notice("calib-done", "calibration: anchor set")
                return f"ERR calibrating: {K_ANCHOR}/{K_ANCHOR} clean PPG windows, anchor set"
            # The cuff reading expired without enough clean PPG to anchor it.
            # Reporting population numbers as if calibrated would be exactly
            # the silent fallback load_calibration() refuses to make.
            reason = ("calibration failed: no clean PPG within "
                      f"{MAX_ANCHOR_GAP_S / 60:g} min of the cuff reading; restart with a fresh one")
            self._notice("calib-failed", reason)
            return "ERR " + reason

        status = "calibrated" if result["mode"] == "P4" else "population"

        # "chưa hiệu chuẩn" is already carried by the population status.
        warnings = [w for w in result["canh_bao"].split("; ")
                    if w and result["mode"] == "P4"]
        if warnings:
            status += "_lowq"
            self._notice("warn", "model warning: " + "; ".join(warnings))
        else:
            self._notice("")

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

            try:
                line = self.predict_window(ecg, ppg)
            except Exception as exc:
                # A single unusable window must not kill acquisition, and the
                # reply must still be exactly one line to keep the stream in sync.
                line = "ERR " + f"{type(exc).__name__}: {exc}".replace("\n", " ")

            stdout.write(line + "\n")
            stdout.flush()


def synthetic_ppg(n=BLOCK, fs=FS, bpm=72.0, seed=0):
    """Clean upward PPG pulse train, for the self-test and the unit tests."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / fs
    phase = (t * bpm / 60.0) % 1.0
    pulse = np.exp(-((phase - 0.15) / 0.07) ** 2) + 0.35 * np.exp(-((phase - 0.45) / 0.08) ** 2)
    return 1.5 + 0.4 * pulse + 0.005 * rng.standard_normal(n)


def _selftest():
    service = BPInferenceService(clock=lambda: 0.0)
    for k in range(6):
        t_end = (k + 1) * BLOCK / FS
        print(service.predict_window(None, synthetic_ppg(seed=k), t_end=t_end))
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
        # BP_CALIB_SBP, a missing model directory) instead of "Broken pipe".
        sys.stderr.write(f"bp_infer_service: startup failed: {exc}\n")
        sys.stderr.flush()
        sys.stdout.write(f"ERR startup: {exc}\n")
        sys.stdout.flush()
        return 1

    offset = service.estimator.offset if service.device_offset else None
    print(f"bp_infer_service: model {service.model_dir}, device offset {describe_offset(offset)}, "
          f"threads {service.threads}",
          file=sys.stderr, flush=True)
    return service.serve()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
