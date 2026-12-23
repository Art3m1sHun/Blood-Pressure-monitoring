"""Acquisition and data access shared by the tools. No toolkit imports belong here.

Run bin/gateway, let it fill current_session.db, read sensor_data and
bp_estimate. tools/oled_display.py reads bp_estimate through it.

Both ECG and PPG are inputs, the model needs both, and the CSV export carries
both. bin/sensor_iio is PPG-only (the kernel driver buffers one channel) and
sends ECG as 0.0, so it records but never yields a blood-pressure number.
"""

from __future__ import annotations

import csv
import os
import signal
import sqlite3
import subprocess
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# The gateway resolves current_session.db, sessions/ and its log FIFO against
# its own working directory, so it is started in REPO_ROOT and every path here
# is anchored there too. Otherwise launching a GUI from another directory
# leaves the two halves reading and writing different files.
REPO_ROOT = Path(__file__).resolve().parent.parent
BIN_DIR = REPO_ROOT / "bin"
GATEWAY_BIN = BIN_DIR / "gateway"
SENSOR_BIN = BIN_DIR / "sensor"
SENSOR_IIO_BIN = BIN_DIR / "sensor_iio"
SENSOR_SIM_BIN = BIN_DIR / "sensor_sim"
INFER_SERVICE = REPO_ROOT / "model_ai" / "bp_infer_service.py"
ASSET_DIR = REPO_ROOT / "assets"

EXPORT_DIR = REPO_ROOT / "patient_records"
SESSIONS_DIR = REPO_ROOT / "sessions"
CURRENT_DB = REPO_ROOT / "current_session.db"
GATEWAY_LOG = REPO_ROOT / "gateway.log"

BUILD_HINT = "Run scripts/build.sh before starting acquisition."
MODEL_IMPORTS = "import numpy, scipy, onnxruntime"

# Acquisition constants, kept in step with include/bpmon/config.h.
SAMPLE_RATE_HZ = 125.0
ECG_BAND = "0.67-30 Hz"
PPG_BAND = "0.7-10 Hz"

# Same boundary as README.md and model_ai/README.md. With one cuff reading the
# model reports SBP MAE 9.0 mmHg in the first 15 min, rising to 12.8 mmHg after
# 2-4 h (cross-validation on its training data; on this sensor, at rest, it did
# worse than repeating the cuff reading, see model_ai/README.md);
# AAMI/ISO 81060-2 requires the mean error within 5 mmHg. Keep this on screen
# whenever a number is on screen.
ACCURACY_NOTICE = (
    "Research and education only — not a blood-pressure measuring device. "
    "Model error SBP MAE 9.0-12.8 mmHg, growing with time since the cuff reading; "
    "AAMI/ISO 81060-2 requires within 5 mmHg."
)


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ExportResult:
    path: Path
    source_db: Path
    row_count: int


@dataclass(frozen=True)
class Estimate:
    row_id: int
    timestamp: str
    sbp: float
    dbp: float
    status: str

    @property
    def calibrated(self) -> bool:
        return not self.status.startswith("population")

    @property
    def low_quality(self) -> bool:
        return self.status.endswith("_lowq")

    @property
    def trustworthy(self) -> bool:
        return self.calibrated and not self.low_quality

    def warnings(self) -> list[str]:
        """Every reason this number should not be taken at face value.

        Both can apply at once, and neither may be dropped: a reading that
        looks like a measurement but is not one is the failure this codebase
        keeps hitting.
        """

        reasons = []

        if self.low_quality:
            # The service tags _lowq for model warnings, not signal quality:
            # windows that fail the signal quality check never get a number.
            reasons.append(
                "MODEL WARNING — do not trust this reading. The cuff reading is "
                "more than 30 min old; take a new one and restart acquisition."
            )

        if not self.calibrated:
            reasons.append(
                "NOT CALIBRATED — this is the training-population mean, not this "
                "patient. Enter a cuff reference and restart acquisition."
            )

        return reasons


def parse_port(value: str) -> int:
    try:
        port = int(value.strip())
    except ValueError as exc:
        raise ValueError("Port must be a whole number.") from exc

    if port < 1 or port > 65535:
        raise ValueError("Port must be between 1 and 65535.")

    return port


def parse_calibration(sbp_text: str, dbp_text: str) -> tuple[float, float] | None:
    """Validate the cuff reference pair.

    Returns None when both fields are blank (recording only: the model gives no
    estimate without a cuff reading). Supplying only one is rejected here for
    the same reason the service rejects it: half a calibration is far more
    likely to be a typo than an intent.
    """

    sbp_text = sbp_text.strip()
    dbp_text = dbp_text.strip()

    if not sbp_text and not dbp_text:
        return None

    if not sbp_text or not dbp_text:
        raise ValueError(
            "Calibration needs both SBP and DBP, or neither. "
            "Leave both blank to record without estimates."
        )

    try:
        sbp = float(sbp_text)
        dbp = float(dbp_text)
    except ValueError as exc:
        raise ValueError("Calibration SBP and DBP must be numbers.") from exc

    if not 40.0 <= sbp <= 300.0:
        raise ValueError("Calibration SBP must be between 40 and 300 mmHg.")

    if not 20.0 <= dbp <= 200.0:
        raise ValueError("Calibration DBP must be between 20 and 200 mmHg.")

    if sbp <= dbp:
        raise ValueError("Calibration SBP must be greater than DBP.")

    return sbp, dbp


def find_model_python() -> str | None:
    """Locate an interpreter that can actually run the ONNX model.

    Mirrors the search in the ./blood_pressure launcher. Returns None when no
    candidate has numpy + scipy + onnxruntime, in which case acquisition still
    works and only the estimates are unavailable.
    """

    configured = os.environ.get("BP_PYTHON", "").strip()
    candidates = [configured] if configured else [
        str(Path.home() / "anaconda3/envs/Blood_Pressure/bin/python"),
        str(Path.home() / "miniconda3/envs/Blood_Pressure/bin/python"),
        "python3",
    ]

    for candidate in candidates:
        if not candidate:
            continue
        try:
            completed = subprocess.run(
                [candidate, "-c", MODEL_IMPORTS],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            continue

        if completed.returncode == 0:
            return candidate

    return None


# --------------------------------------------------------------------------
# Blood-pressure category (AHA bands, as in the Figma design)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Category:
    label: str
    color: str
    description: str


CATEGORY_RANGES = (
    ("Normal", "< 120/80", "#2ec99e"),
    ("Elevated", "120-129/<80", "#f5a623"),
    ("Stage 1", "130-139/80-89", "#f5a623"),
    ("Stage 2", ">=140/>=90", "#e8375a"),
    ("Crisis", ">180/>120", "#e8375a"),
)


def classify(systolic: float, diastolic: float) -> Category:
    """AHA category of a pressure pair.

    This labels the *number*, not the patient. The model's error spans whole
    categories, so a label here is never a diagnosis; callers must keep the
    accuracy notice and any _lowq / population warning visible alongside it.
    """

    if systolic < 120 and diastolic < 80:
        return Category("Normal", "#2ec99e", "Optimal range")
    if systolic < 130 and diastolic < 80:
        return Category("Elevated", "#f5a623", "Monitor closely")
    if systolic < 140 or diastolic < 90:
        return Category("Stage 1", "#f5a623", "Consult physician")
    if systolic < 180 or diastolic < 120:
        return Category("Stage 2", "#e8375a", "Medical attention")
    return Category("Crisis", "#e8375a", "Emergency")


# --------------------------------------------------------------------------
# Pulse rate from the conditioned PPG
# --------------------------------------------------------------------------

# Same plausible range as the model's signal quality check (model_ai/sqi.py).
HR_MIN_BPM = 40.0
HR_MAX_BPM = 180.0
# Minimum spacing between beats (200 bpm). Not enough on its own to skip the
# second hump of a beat: on the ADS1115 board it comes 0.30 s after the
# systolic peak and rises above 60 % of the span.
HR_REFRACTORY_S = 0.3
# A beat must stand out from the troughs on both sides by this fraction of the
# 5-95 % amplitude. The second hump sits on the falling edge of the beat, so
# its prominence is small even when it is tall.
HR_MIN_PROMINENCE = 0.5
# Every beat interval must lie within this fraction of the median. Looser
# settings (20 %, or only 80 % of intervals) let band-passed noise through as a
# plausible rate in up to a fifth of windows; this rejected all of 300.
HR_TOLERANCE = 0.15


def _prominent_peaks(x: list[float], min_prominence: float, min_distance: int) -> list[int]:
    """Local maxima with at least min_prominence, at least min_distance apart.

    Prominence is how far a peak rises above the higher of the two lowest
    points between it and the nearest taller sample on each side (as
    scipy.signal.find_peaks defines it). Of two peaks closer than
    min_distance, the taller one is kept."""

    n = len(x)
    candidates = []
    i = 1
    while i < n - 1:
        if x[i - 1] < x[i]:
            plateau_end = i
            while plateau_end + 1 < n and x[plateau_end + 1] == x[i]:
                plateau_end += 1
            if plateau_end + 1 < n and x[plateau_end + 1] < x[i]:
                candidates.append((i + plateau_end) // 2)
            i = plateau_end + 1
        else:
            i += 1

    prominent = []
    for p in candidates:
        height = x[p]
        left_min = height
        j = p - 1
        while j >= 0 and x[j] <= height:
            left_min = min(left_min, x[j])
            j -= 1
        right_min = height
        j = p + 1
        while j < n and x[j] <= height:
            right_min = min(right_min, x[j])
            j += 1
        if height - max(left_min, right_min) >= min_prominence:
            prominent.append(p)

    kept: list[int] = []
    for p in sorted(prominent, key=lambda q: x[q], reverse=True):
        if all(abs(p - q) >= min_distance for q in kept):
            kept.append(p)
    return sorted(kept)


def estimate_pulse_rate(
    ppg: list[float],
    fs: float = SAMPLE_RATE_HZ,
) -> float | None:
    """Rough pulse rate from systolic peaks in the band-passed PPG.

    Returns None whenever the result would not be believable — too few peaks,
    a flat trace, irregular intervals, or a rate outside 40-180 bpm. A
    displayed "--" is worth more than a plausible-looking number derived from
    a finger that has slipped out of the clip.
    """

    if len(ppg) < int(fs * 3):
        return None

    ordered = sorted(ppg)
    amplitude = ordered[int(0.95 * (len(ordered) - 1))] - ordered[int(0.05 * (len(ordered) - 1))]

    if amplitude < 1e-6:
        return None

    peaks = _prominent_peaks(ppg, HR_MIN_PROMINENCE * amplitude, int(fs * HR_REFRACTORY_S))

    if len(peaks) < 4:
        return None

    intervals = sorted((b - a) / fs for a, b in zip(peaks, peaks[1:]))
    median = intervals[len(intervals) // 2]

    if median <= 0:
        return None

    if any(abs(i - median) > HR_TOLERANCE * median for i in intervals):
        return None

    bpm = 60.0 / median

    if not HR_MIN_BPM <= bpm <= HR_MAX_BPM:
        return None

    return bpm


# --------------------------------------------------------------------------
# Model service notices
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelNotice:
    """A state change reported by model_ai/bp_infer_service.py on stderr.

    Windows the service refuses (bad PPG, calibration pending or failed) are
    answered with "ERR ..." and never reach bp_estimate, so the database alone
    cannot tell "no new estimate" from "the model is refusing every window".
    The service prints each state change once to stderr, which the gateway
    passes through to the GUI's process output; this is that line, parsed.

    kind is one of "quality", "recovered", "calibrating", "calibrated",
    "calibration_failed", "warning", "startup_failed".
    `blocking` is True while no new estimate will arrive, so a GUI must mark
    the reading on screen as stale instead of letting it look current.
    """

    kind: str
    message: str

    @property
    def blocking(self) -> bool:
        return self.kind in (
            "quality", "calibrating", "calibration_failed", "startup_failed",
        )


_NOTICE_PREFIXES = (
    ("signal quality: recovered", "recovered"),
    ("signal quality: ", "quality"),
    ("calibration: anchor set", "calibrated"),
    ("calibration: ", "calibrating"),
    ("calibration failed: ", "calibration_failed"),
    ("model warning: ", "warning"),
    ("bp_infer_service: startup failed: ", "startup_failed"),
)


def last_refusal() -> str:
    """Why the most recent window gave no estimate; "" if it gave one.

    A refused window leaves nothing in the database, only a line in gateway.log.
    The gateway empties that file when it starts.
    """

    try:
        with GATEWAY_LOG.open("rb") as log:
            log.seek(max(0, log.seek(0, os.SEEK_END) - 8192))
            lines = log.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""

    for line in reversed(lines):
        if "BP estimate SBP=" in line:
            return ""
        if "estimation disabled" in line:
            return "model not running"
        if "BP estimate failed: " in line:
            return line.split("BP estimate failed: ", 1)[1]

    return ""


def parse_model_notice(line: str) -> ModelNotice | None:
    """Recognise a service notice in one line of process output, else None.

    Accepts the line with or without the "[gateway] " label that
    AcquisitionController prefixes.
    """

    text = line.strip()
    if text.startswith("[gateway] "):
        text = text[len("[gateway] "):]

    for prefix, kind in _NOTICE_PREFIXES:
        if text.startswith(prefix):
            return ModelNotice(kind, text)

    return None


# --------------------------------------------------------------------------
# Database access
# --------------------------------------------------------------------------


def _read_only_connection(timeout: float = 0.1) -> sqlite3.Connection:
    return sqlite3.connect(
        f"file:{CURRENT_DB.resolve()}?mode=ro",
        uri=True,
        timeout=timeout,
    )


def current_session_max_sample_id() -> int:
    if not CURRENT_DB.exists():
        return 0

    try:
        with _read_only_connection(1.0) as conn:
            row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM sensor_data").fetchone()
            return int(row[0] if row is not None else 0)
    except sqlite3.Error:
        return 0


def latest_bp_estimate_id() -> int:
    if not CURRENT_DB.exists():
        return 0

    try:
        with _read_only_connection(1.0) as conn:
            row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM bp_estimate").fetchone()
            return int(row[0] if row is not None else 0)
    except sqlite3.Error:
        # The table only exists once a gateway has initialised the database.
        return 0


def fetch_samples(after_id: int, limit: int) -> list[tuple[int, float, float, float]]:
    """(id, timestamp_seconds, ppg, ecg) rows newer than after_id."""

    if not CURRENT_DB.exists():
        return []

    try:
        with _read_only_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, timestamp, ppg, ecg
                FROM sensor_data
                WHERE id > ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (after_id, limit),
            ).fetchall()
    except sqlite3.Error:
        return []

    samples = []
    for sample_id, timestamp, ppg, ecg in rows:
        try:
            seconds = float(timestamp)
        except (TypeError, ValueError):
            seconds = float(sample_id)
        samples.append((int(sample_id), seconds, float(ppg), float(ecg)))

    return samples


def fetch_estimates(after_id: int) -> list[Estimate]:
    if not CURRENT_DB.exists():
        return []

    try:
        with _read_only_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, timestamp, sbp, dbp, status
                FROM bp_estimate
                WHERE id > ?
                ORDER BY id ASC
                """,
                (after_id,),
            ).fetchall()
    except sqlite3.Error:
        # bp_estimate does not exist until a gateway has initialised the
        # database, and the writer may hold the lock. Both are transient.
        return []

    return [
        Estimate(int(row[0]), str(row[1]), float(row[2]), float(row[3]), str(row[4]))
        for row in rows
    ]


def existing_session_databases() -> set[Path]:
    if not SESSIONS_DIR.exists():
        return set()
    return {path.resolve() for path in SESSIONS_DIR.glob("session_*.db")}


def discard_session_files(exclude: set[Path]) -> list[Path]:
    """Deletes what a stopped session left on disk; returns the removed paths.

    That is every sessions/session_*.db not in `exclude` (the gateway exports
    one on SIGINT) and current_session.db if the export did not happen, each
    with its -wal/-shm files. Session databases that predate the session are
    left alone."""
    targets = [CURRENT_DB]
    if SESSIONS_DIR.exists():
        targets += [
            path for path in SESSIONS_DIR.glob("session_*.db")
            if path.resolve() not in exclude
        ]

    removed = []
    for database in targets:
        for path in (database, Path(f"{database}-wal"), Path(f"{database}-shm")):
            try:
                path.unlink()
                removed.append(path)
            except FileNotFoundError:
                pass
    return removed


def newest_session_database(exclude: set[Path]) -> Path | None:
    if not SESSIONS_DIR.exists():
        return None

    candidates = [
        path
        for path in SESSIONS_DIR.glob("session_*.db")
        if path.resolve() not in exclude
    ]

    if not candidates:
        return None

    return max(candidates, key=lambda path: path.stat().st_mtime)


def default_export_path() -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return EXPORT_DIR / f"patient_signal_{timestamp}.csv"


CSV_FIELDS = [
    "sample_id",
    "timestamp_seconds",
    "ecg",
    "ppg",
    "source_database",
    "exported_at",
]


def export_signal_csv(
    source_db: Path,
    destination: Path,
    minimum_sample_id: int = 0,
) -> ExportResult:
    destination.parent.mkdir(parents=True, exist_ok=True)

    db_uri = f"file:{source_db.resolve()}?mode=ro"
    exported_at = datetime.now().isoformat(timespec="seconds")
    row_count = 0

    with sqlite3.connect(db_uri, uri=True) as conn:
        rows = conn.execute(
            """
            SELECT id, timestamp, ecg, ppg
            FROM sensor_data
            WHERE id > ?
            ORDER BY id ASC
            """,
            (minimum_sample_id,),
        )

        with destination.open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
            writer.writeheader()

            for sample_id, timestamp, ecg, ppg in rows:
                writer.writerow(
                    {
                        "sample_id": sample_id,
                        "timestamp_seconds": timestamp,
                        "ecg": f"{ecg:.6f}",
                        "ppg": f"{ppg:.6f}",
                        "source_database": str(source_db),
                        "exported_at": exported_at,
                    }
                )
                row_count += 1

    return ExportResult(destination, source_db, row_count)


def save_session_metadata(
    source_db: Path,
    calibration: tuple[float, float] | None,
    started_at: str,
) -> None:
    """Record how the session was run, alongside its signals and estimates.

    No demographics: the acquisition takes none. What is stored is what the
    numbers cannot be read without — the cuff reference every estimate is
    relative to, and the accuracy boundary.

    Deliberately not written to current_session.db: the gateway's storage
    thread holds a batch transaction open at 125 Hz, so a second connection
    gets SQLITE_BUSY from CREATE TABLE rather than waiting on the busy
    handler. sessions/session_*.db is only touched once the gateway has
    exported it and exited, so there is no second writer.
    """

    with sqlite3.connect(str(source_db)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS session_info(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                saved_at TEXT NOT NULL,
                calib_sbp REAL,
                calib_dbp REAL,
                mode TEXT NOT NULL,
                sample_rate_hz REAL NOT NULL,
                ppg_band TEXT NOT NULL,
                accuracy_notice TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO session_info(
                started_at, saved_at, calib_sbp, calib_dbp, mode,
                sample_rate_hz, ppg_band, accuracy_notice
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                started_at,
                datetime.now().isoformat(timespec="seconds"),
                calibration[0] if calibration else None,
                calibration[1] if calibration else None,
                "calibrated" if calibration else "none",
                SAMPLE_RATE_HZ,
                PPG_BAND,
                ACCURACY_NOTICE,
            ),
        )
        conn.commit()


def session_summary(source_db: Path) -> dict[str, int]:
    """Row counts of a session database, for reporting after an export."""

    counts = {"sensor_data": 0, "bp_estimate": 0, "session_info": 0}

    try:
        with sqlite3.connect(f"file:{source_db.resolve()}?mode=ro", uri=True) as conn:
            for table in counts:
                try:
                    row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
                    counts[table] = int(row[0]) if row else 0
                except sqlite3.Error:
                    counts[table] = 0
    except sqlite3.Error:
        pass

    return counts


def export_estimates_csv(source_db: Path, destination: Path) -> int:
    """Write the session's blood-pressure estimates beside the signal CSV.

    The status column travels with the numbers on purpose: an exported
    'population' or '_lowq' reading must stay identifiable as one.
    """

    destination.parent.mkdir(parents=True, exist_ok=True)
    exported_at = datetime.now().isoformat(timespec="seconds")
    fields = [
        "estimate_id",
        "timestamp",
        "sbp_mmhg",
        "dbp_mmhg",
        "status",
        "trustworthy",
        "accuracy_notice",
        "source_database",
        "exported_at",
    ]
    row_count = 0

    with sqlite3.connect(f"file:{source_db.resolve()}?mode=ro", uri=True) as conn:
        try:
            rows = conn.execute(
                "SELECT id, timestamp, sbp, dbp, status FROM bp_estimate ORDER BY id ASC"
            ).fetchall()
        except sqlite3.Error:
            rows = []

    with destination.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fields)
        writer.writeheader()

        for estimate_id, timestamp, sbp, dbp, status in rows:
            estimate = Estimate(int(estimate_id), str(timestamp), float(sbp), float(dbp), str(status))
            writer.writerow(
                {
                    "estimate_id": estimate_id,
                    "timestamp": timestamp,
                    "sbp_mmhg": f"{float(sbp):.1f}",
                    "dbp_mmhg": f"{float(dbp):.1f}",
                    "status": status,
                    "trustworthy": "yes" if estimate.trustworthy else "no",
                    "accuracy_notice": ACCURACY_NOTICE,
                    "source_database": str(source_db),
                    "exported_at": exported_at,
                }
            )
            row_count += 1

    return row_count


# --------------------------------------------------------------------------
# Process control
# --------------------------------------------------------------------------


class AcquisitionController:
    """Starts and stops bin/gateway and its sensor client.

    Output lines from both processes are pushed to `on_output`, which is
    called from reader threads and must be safe to call from one.
    """

    def __init__(self, on_output) -> None:
        self.on_output = on_output
        self.gateway: subprocess.Popen[str] | None = None
        self.sensor: subprocess.Popen[str] | None = None
        self.model_python: str | None = None

    # -- environment --------------------------------------------------------

    def build_environment(
        self,
        calibration: tuple[float, float] | None,
    ) -> dict[str, str]:
        environment = dict(os.environ)
        environment["BP_SERVICE"] = str(INFER_SERVICE)

        if self.model_python is not None:
            environment["BP_PYTHON"] = self.model_python

        if calibration is None:
            # A stale pair inherited from the parent environment would silently
            # calibrate this patient against someone else's cuff reading.
            environment.pop("BP_CALIB_SBP", None)
            environment.pop("BP_CALIB_DBP", None)
        else:
            environment["BP_CALIB_SBP"] = f"{calibration[0]:g}"
            environment["BP_CALIB_DBP"] = f"{calibration[1]:g}"

        return environment

    # -- lifecycle ----------------------------------------------------------

    def start_gateway(
        self,
        port: int,
        calibration: tuple[float, float] | None,
    ) -> None:
        if not GATEWAY_BIN.exists():
            raise FileNotFoundError(f"{GATEWAY_BIN} was not found. {BUILD_HINT}")

        self.gateway = self._spawn(
            "gateway",
            [str(GATEWAY_BIN), str(port)],
            env=self.build_environment(calibration),
        )

    def start_sensor(self, host: str, port: int, simulated: bool, bpm: int = 72) -> None:
        # BP_SENSOR=iio (set by `./blood_pressure --iio`) reads the ADS1115
        # through the kernel IIO driver instead of /dev/i2c.
        if simulated:
            binary = SENSOR_SIM_BIN
        elif os.environ.get("BP_SENSOR") == "iio":
            binary = SENSOR_IIO_BIN
        else:
            binary = SENSOR_BIN

        if not binary.exists():
            raise FileNotFoundError(f"{binary} was not found. {BUILD_HINT}")

        command = [str(binary), host, str(port)]
        if simulated:
            command.append(str(bpm))

        self.sensor = self._spawn("sensor", command)

    def _spawn(
        self,
        label: str,
        command: list[str],
        env: dict[str, str] | None = None,
    ) -> subprocess.Popen[str]:
        process = subprocess.Popen(
            command,
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            start_new_session=True,
        )

        threading.Thread(
            target=self._drain,
            args=(label, process),
            daemon=True,
        ).start()

        return process

    def _drain(self, label: str, process: subprocess.Popen[str]) -> None:
        if process.stdout is None:
            return

        for line in process.stdout:
            self.on_output(f"[{label}] {line.rstrip()}")

        self.on_output(f"[{label}] exited with code {process.wait()}")

    def is_running(self) -> bool:
        return self.gateway is not None and self.gateway.poll() is None

    def stop(self) -> None:
        """SIGINT the gateway so it exports the session, then clean up."""

        if self.gateway is not None and self.gateway.poll() is None:
            try:
                os.killpg(self.gateway.pid, signal.SIGINT)
                self.on_output("[gui] Sent SIGINT to gateway.")
            except ProcessLookupError:
                pass

            try:
                self.gateway.wait(timeout=12)
            except subprocess.TimeoutExpired:
                self.on_output("[gui] gateway did not stop in time; terminating.")
                self._terminate(self.gateway, "gateway")

        self._terminate(self.sensor, "sensor")
        self.gateway = None
        self.sensor = None

    def _terminate(self, process: subprocess.Popen[str] | None, label: str) -> None:
        if process is None or process.poll() is not None:
            return

        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return

        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
                self.on_output(f"[gui] Forced {label} process to stop.")
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
