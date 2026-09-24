"""Acquisition and data access for the GUIs. No toolkit imports belong here.

Both patient_gui.py (Tkinter) and bpmon_gui.app (PyQt5) drive the same
pipeline: run bin/gateway, let it fill current_session.db, read sensor_data
for the live plot, bp_estimate for the reading and window_quality for whether
the latest window produced one at all.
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
SENSOR_SIM_BIN = BIN_DIR / "sensor_sim"
INFER_SERVICE = REPO_ROOT / "src" / "bpmon_ml" / "serving" / "infer_service.py"
ASSET_DIR = REPO_ROOT / "assets"

# Which model directory infer_service.py loads (see BP_MODEL_DIR there).
# Keyed by the same mode string the sidebar's model toggle uses. PPG-ECG is
# the default; "PPG" is PPG plus optional demographics. A model directory
# whose feature_order.json matches neither extractor fails fast in
# CalibResidualBPPredictor.__init__.
MODEL_AI_DIR = REPO_ROOT / "models"
DEFAULT_MODEL_MODE = "PPG-ECG"
MODEL_DIRS = {
    "PPG-ECG": MODEL_AI_DIR / "PPG-ECG-model",
    "PPG": MODEL_AI_DIR / "PPG-model",
}

EXPORT_DIR = REPO_ROOT / "data" / "raw" / "patient_records"
SESSIONS_DIR = REPO_ROOT / "data" / "raw" / "sessions"
CURRENT_DB = REPO_ROOT / "current_session.db"

# Written by bpmon_gui.app.main() while the GUI is up, removed on exit.
# `./blood_pressure --stop` reads this to find the running GUI's PID and
# signal it (SIGUSR1) to stop and export -- see MainWindow's signal handler.
GUI_PID_FILE = REPO_ROOT / ".bp_gui.pid"

BUILD_HINT = "Run scripts/build.sh before starting acquisition."
MODEL_IMPORTS = "import numpy, scipy, onnxruntime"

# Acquisition constants, kept in step with include/bpmon/config.h.
SAMPLE_RATE_HZ = 125.0
ECG_BAND = "0.5-40 Hz"
PPG_BAND = "0.5-8 Hz"

# Same boundary as README.md and report.txt. Both shipped models report SBP
# MAE 9.64 mmHg; AAMI/ISO 81060-2 requires the mean error within 5 mmHg. Keep this
# on screen whenever a number is on screen.
ACCURACY_NOTICE = (
    "Research and education only — not a blood-pressure measuring device. "
    "Model error SBP MAE 9.64 mmHg; AAMI/ISO 81060-2 requires within 5 mmHg."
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
class PatientInfo:
    age: float | None
    height_cm: float | None
    weight_kg: float | None
    gender: str | None
    bmi: float | None


@dataclass(frozen=True)
class Estimate:
    row_id: int
    timestamp: str
    sbp: float
    dbp: float
    status: str
    # SQI of the window the estimate came from; None for sessions recorded
    # before 2026-09-25, which had no signal quality index.
    sqi: float | None = None

    @property
    def calibrated(self) -> bool:
        return not self.status.startswith("population")

    @property
    def low_quality(self) -> bool:
        return self.status.endswith("_lowq")

    @property
    def unverified(self) -> bool:
        # Only in sessions recorded before 2026-09-24: the PPG-only model then
        # ran 10 signal features and the demographic block through formulas
        # that did not match its training code (see
        # models/PPG-model/FEATURE_PROVENANCE.md). Current readings never
        # carry it, but stored ones must keep their warning.
        return "_unverified" in self.status

    @property
    def trustworthy(self) -> bool:
        return self.calibrated and not self.low_quality and not self.unverified

    def warnings(self) -> list[str]:
        """Every reason this number should not be taken at face value.

        All three can apply at once, and none may be dropped: a reading that
        looks like a measurement but is not one is the failure this codebase
        keeps hitting.
        """

        reasons = []

        if self.low_quality:
            reasons.append(
                "LOW SIGNAL QUALITY — do not trust this reading. "
                "Check the ECG electrodes and the PPG finger clip."
            )

        if not self.calibrated:
            reasons.append(
                "NOT CALIBRATED — this is the training-population mean, not this "
                "patient. Enter a cuff reference and restart acquisition."
            )

        if self.unverified:
            reasons.append(
                "WRONG PPG-ONLY FEATURES — recorded before the 2026-09-24 fix, when "
                "10 of this model's signal features and its demographic inputs did "
                "not match its training code (see models/PPG-model/"
                "FEATURE_PROVENANCE.md). Do not use this reading."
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

    Returns None when both fields are blank (population mode). Supplying only
    one is rejected here for the same reason the service rejects it: half a
    calibration is far more likely to be a typo than an intent.
    """

    sbp_text = sbp_text.strip()
    dbp_text = dbp_text.strip()

    if not sbp_text and not dbp_text:
        return None

    if not sbp_text or not dbp_text:
        raise ValueError(
            "Calibration needs both SBP and DBP, or neither. "
            "Leave both blank to run in population mode."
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


def compute_bmi(height_cm: float | None, weight_kg: float | None) -> float | None:
    if not height_cm or not weight_kg or height_cm <= 0 or weight_kg <= 0:
        return None

    height_m = height_cm / 100.0
    return weight_kg / (height_m * height_m)


def parse_patient_info(
    age_text: str,
    height_text: str,
    weight_text: str,
    gender_text: str,
) -> PatientInfo:
    """Optional context for session_info: never fed to the model, never
    blocks acquisition or export. Unlike parse_calibration, a bad or blank
    field becomes None rather than an error -- this is display/record-keeping
    context, not a value the estimate is computed relative to.
    """

    def optional_float(text: str) -> float | None:
        text = text.strip()
        if not text:
            return None
        try:
            value = float(text)
        except ValueError:
            return None
        return value if value > 0 else None

    age = optional_float(age_text)
    height = optional_float(height_text)
    weight = optional_float(weight_text)
    gender = gender_text.strip() if gender_text and gender_text != "—" else None

    return PatientInfo(
        age=age,
        height_cm=height,
        weight_kg=weight,
        gender=gender,
        bmi=compute_bmi(height, weight),
    )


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
# Heart rate from the conditioned ECG
# --------------------------------------------------------------------------

HR_MIN_BPM = 40.0
HR_MAX_BPM = 200.0
HR_REFRACTORY_S = 0.25


def estimate_heart_rate(
    ecg: list[float],
    fs: float = SAMPLE_RATE_HZ,
) -> float | None:
    """Rough heart rate from R-peaks in the band-passed ECG.

    Returns None whenever the result would not be believable — too few peaks,
    a flat trace, or a rate outside 40-200 bpm. A displayed "--" is worth more
    than a plausible-looking number derived from a floating electrode.
    """

    if len(ecg) < int(fs * 3):
        return None

    peak = max(ecg)
    trough = min(ecg)
    span = peak - trough

    if span < 1e-6:
        return None

    threshold = trough + 0.6 * span
    refractory = int(fs * HR_REFRACTORY_S)

    peaks: list[int] = []
    index = 0
    while index < len(ecg):
        if ecg[index] >= threshold:
            run_end = index
            while run_end + 1 < len(ecg) and ecg[run_end + 1] >= threshold:
                run_end += 1
            segment = ecg[index:run_end + 1]
            peaks.append(index + segment.index(max(segment)))
            index = run_end + refractory
        else:
            index += 1

    if len(peaks) < 4:
        return None

    intervals = [(b - a) / fs for a, b in zip(peaks, peaks[1:])]
    intervals.sort()
    median = intervals[len(intervals) // 2]

    if median <= 0:
        return None

    bpm = 60.0 / median

    if not HR_MIN_BPM <= bpm <= HR_MAX_BPM:
        return None

    return bpm


@dataclass(frozen=True)
class WindowQuality:
    """The signal quality verdict on one 10 s window, accepted or not.

    A rejected window was never shown to the model, so it has no estimate:
    while the latest window is rejected, the previous estimate is NOT the
    current reading and must not be displayed as one.
    """

    row_id: int
    timestamp: str
    sqi: float | None
    sqi_ecg: float | None  # None for the PPG-only model
    sqi_ppg: float | None
    accepted: bool
    reason: str

    def rejection_notice(self) -> str:
        sqi = "?" if self.sqi is None else f"{self.sqi:.2f}"
        return (
            f"SIGNAL REJECTED (SQI {sqi}) — no estimate for this window: {self.reason}"
        )


def rejection_rate(windows: list[WindowQuality]) -> tuple[int, int]:
    """(rejected, total) over the given windows."""
    return sum(not w.accepted for w in windows), len(windows)


# --------------------------------------------------------------------------
# Database access
# --------------------------------------------------------------------------


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    return any(row[1] == column for row in conn.execute(f"PRAGMA table_info({table})"))


def _select_estimates(conn: sqlite3.Connection, after_id: int = 0) -> list[Estimate]:
    # Sessions recorded before 2026-09-25 have no sqi column.
    sqi = "sqi" if _has_column(conn, "bp_estimate", "sqi") else "NULL"
    rows = conn.execute(
        f"""
        SELECT id, timestamp, sbp, dbp, status, {sqi}
        FROM bp_estimate
        WHERE id > ?
        ORDER BY id ASC
        """,
        (after_id,),
    ).fetchall()
    return [
        Estimate(
            int(row[0]), str(row[1]), float(row[2]), float(row[3]), str(row[4]),
            None if row[5] is None else float(row[5]),
        )
        for row in rows
    ]


def _optional_float(value) -> float | None:
    return None if value is None else float(value)


def _select_window_quality(conn: sqlite3.Connection, after_id: int = 0) -> list[WindowQuality]:
    rows = conn.execute(
        """
        SELECT id, timestamp, sqi, sqi_ecg, sqi_ppg, accepted, reason
        FROM window_quality
        WHERE id > ?
        ORDER BY id ASC
        """,
        (after_id,),
    ).fetchall()
    return [
        WindowQuality(
            int(row[0]), str(row[1]), _optional_float(row[2]), _optional_float(row[3]),
            _optional_float(row[4]), bool(row[5]), str(row[6]),
        )
        for row in rows
    ]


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
    """(id, timestamp_seconds, ecg, ppg) rows newer than after_id."""

    if not CURRENT_DB.exists():
        return []

    try:
        with _read_only_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, timestamp, ecg, ppg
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
    for sample_id, timestamp, ecg, ppg in rows:
        try:
            seconds = float(timestamp)
        except (TypeError, ValueError):
            seconds = float(sample_id)
        samples.append((int(sample_id), seconds, float(ecg), float(ppg)))

    return samples


def fetch_estimates(after_id: int) -> list[Estimate]:
    if not CURRENT_DB.exists():
        return []

    try:
        with _read_only_connection() as conn:
            return _select_estimates(conn, after_id)
    except sqlite3.Error:
        # bp_estimate does not exist until a gateway has initialised the
        # database, and the writer may hold the lock. Both are transient.
        return []


def latest_window_quality_id() -> int:
    if not CURRENT_DB.exists():
        return 0

    try:
        with _read_only_connection(1.0) as conn:
            row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM window_quality").fetchone()
            return int(row[0] if row is not None else 0)
    except sqlite3.Error:
        return 0


def fetch_window_quality(after_id: int) -> list[WindowQuality]:
    if not CURRENT_DB.exists():
        return []

    try:
        with _read_only_connection() as conn:
            return _select_window_quality(conn, after_id)
    except sqlite3.Error:
        # Same transient cases as fetch_estimates.
        return []


def existing_session_databases() -> set[Path]:
    if not SESSIONS_DIR.exists():
        return set()
    return {path.resolve() for path in SESSIONS_DIR.glob("session_*.db")}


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
    patient: PatientInfo | None = None,
) -> None:
    """Record how the session was run, alongside its signals and estimates.

    What is stored is what the numbers cannot be read without -- the cuff
    reference every estimate is relative to, and the accuracy boundary --
    plus, if supplied, the patient context shown on the GUI's History page.
    `patient` is display/record-keeping only: the model takes no demographic
    input, so a missing or blank field here never affects an estimate.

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
                ecg_band TEXT NOT NULL,
                ppg_band TEXT NOT NULL,
                accuracy_notice TEXT NOT NULL,
                patient_age REAL,
                patient_height_cm REAL,
                patient_weight_kg REAL,
                patient_gender TEXT,
                patient_bmi REAL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO session_info(
                started_at, saved_at, calib_sbp, calib_dbp, mode,
                sample_rate_hz, ecg_band, ppg_band, accuracy_notice,
                patient_age, patient_height_cm, patient_weight_kg,
                patient_gender, patient_bmi
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                started_at,
                datetime.now().isoformat(timespec="seconds"),
                calibration[0] if calibration else None,
                calibration[1] if calibration else None,
                "calibrated" if calibration else "population",
                SAMPLE_RATE_HZ,
                ECG_BAND,
                PPG_BAND,
                ACCURACY_NOTICE,
                patient.age if patient else None,
                patient.height_cm if patient else None,
                patient.weight_kg if patient else None,
                patient.gender if patient else None,
                patient.bmi if patient else None,
            ),
        )
        conn.commit()


def session_summary(source_db: Path) -> dict[str, int]:
    """Row counts of a session database, for reporting after an export."""

    counts = {"sensor_data": 0, "bp_estimate": 0, "window_quality": 0, "session_info": 0}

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
        "sqi",
        "trustworthy",
        "accuracy_notice",
        "source_database",
        "exported_at",
    ]
    row_count = 0

    with sqlite3.connect(f"file:{source_db.resolve()}?mode=ro", uri=True) as conn:
        try:
            estimates = _select_estimates(conn)
        except sqlite3.Error:
            estimates = []

    with destination.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fields)
        writer.writeheader()

        for estimate in estimates:
            writer.writerow(
                {
                    "estimate_id": estimate.row_id,
                    "timestamp": estimate.timestamp,
                    "sbp_mmhg": f"{estimate.sbp:.1f}",
                    "dbp_mmhg": f"{estimate.dbp:.1f}",
                    "status": estimate.status,
                    "sqi": "" if estimate.sqi is None else f"{estimate.sqi:.3f}",
                    "trustworthy": "yes" if estimate.trustworthy else "no",
                    "accuracy_notice": ACCURACY_NOTICE,
                    "source_database": str(source_db),
                    "exported_at": exported_at,
                }
            )
            row_count += 1

    return row_count


def export_quality_csv(source_db: Path, destination: Path) -> tuple[int, int]:
    """Write every window's quality verdict; returns (rejected, total).

    The rejected windows are the other half of the estimate CSV: without
    them, a session that produced 5 estimates from 60 windows reads the same
    as one that produced 5 from 5. Sessions from before 2026-09-25 have no
    window_quality table and export an empty file.
    """

    destination.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(f"file:{source_db.resolve()}?mode=ro", uri=True) as conn:
        try:
            windows = _select_window_quality(conn)
        except sqlite3.Error:
            windows = []

    def fmt(x: float | None) -> str:
        return "" if x is None else f"{x:.3f}"

    with destination.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["window_id", "timestamp", "sqi", "sqi_ecg", "sqi_ppg", "accepted", "reason"])
        for w in windows:
            writer.writerow([w.row_id, w.timestamp, fmt(w.sqi), fmt(w.sqi_ecg), fmt(w.sqi_ppg),
                             "yes" if w.accepted else "no", w.reason])

    return rejection_rate(windows)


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
        model_mode: str | None = None,
        patient: PatientInfo | None = None,
    ) -> dict[str, str]:
        environment = dict(os.environ)
        environment["BP_SERVICE"] = str(INFER_SERVICE)
        environment["BP_MODEL_DIR"] = str(
            MODEL_DIRS.get(model_mode, MODEL_DIRS[DEFAULT_MODEL_MODE])
        )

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

        # Read by every model with demographic inputs (both shipped models)
        # -- see infer_service.py's load_patient_info() and
        # bpmon_ml/features/demographics.py. Each field is independent (unlike
        # calibration's all-or-nothing rule) and a stale value must not
        # survive to the next patient, so every field is explicitly popped
        # first and only set when actually provided.
        for env_name in ("BP_PATIENT_AGE", "BP_PATIENT_HEIGHT", "BP_PATIENT_WEIGHT",
                         "BP_PATIENT_GENDER"):
            environment.pop(env_name, None)
        if patient is not None:
            if patient.age is not None:
                environment["BP_PATIENT_AGE"] = f"{patient.age:g}"
            if patient.height_cm is not None:
                environment["BP_PATIENT_HEIGHT"] = f"{patient.height_cm:g}"
            if patient.weight_kg is not None:
                environment["BP_PATIENT_WEIGHT"] = f"{patient.weight_kg:g}"
            if patient.gender is not None:
                environment["BP_PATIENT_GENDER"] = patient.gender

        return environment

    # -- lifecycle ----------------------------------------------------------

    def start_gateway(
        self,
        port: int,
        calibration: tuple[float, float] | None,
        model_mode: str | None = None,
        patient: PatientInfo | None = None,
    ) -> None:
        if not GATEWAY_BIN.exists():
            raise FileNotFoundError(f"{GATEWAY_BIN} was not found. {BUILD_HINT}")

        self.gateway = self._spawn(
            "gateway",
            [str(GATEWAY_BIN), str(port)],
            env=self.build_environment(calibration, model_mode, patient),
        )

    def start_sensor(self, host: str, port: int, simulated: bool, bpm: int = 72) -> None:
        binary = SENSOR_SIM_BIN if simulated else SENSOR_BIN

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
