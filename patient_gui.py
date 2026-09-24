#!/usr/bin/env python3
"""GUI for patient data entry, signal acquisition, and CSV export."""

from __future__ import annotations

import csv
import os
import queue
import signal
import sqlite3
import subprocess
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk


GENDERS = ("Female", "Male", "Other", "Prefer not to say")

# The gateway resolves current_session.db, sessions/ and its log FIFO against
# its own working directory, so it is started in REPO_ROOT and every path here
# is anchored there too. Otherwise launching the GUI from another directory
# leaves the two halves reading and writing different files.
REPO_ROOT = Path(__file__).resolve().parent
BIN_DIR = REPO_ROOT / "bin"
GATEWAY_BIN = BIN_DIR / "gateway"
SENSOR_BIN = BIN_DIR / "sensor"
BUILD_HINT = "Run scripts/build.sh before starting acquisition."

EXPORT_DIR = REPO_ROOT / "data" / "raw" / "patient_records"
SESSIONS_DIR = REPO_ROOT / "data" / "raw" / "sessions"
CURRENT_DB = REPO_ROOT / "current_session.db"
INFER_SERVICE = REPO_ROOT / "src" / "bpmon_ml" / "serving" / "infer_service.py"
PLOT_WINDOW_SIZE = 500
PLOT_REFRESH_MS = 250
BP_REFRESH_MS = 1000
DB_POLL_LIMIT = 300

# Same boundary as README.md and report.txt. Both shipped models report SBP
# MAE 9.64 mmHg; AAMI/ISO 81060-2 requires the mean error within 5 mmHg. Keep this
# on screen whenever a number is on screen.
ACCURACY_NOTICE = (
    "Research and education only — not a blood-pressure measuring device. "
    "Model error SBP MAE 9.64 mmHg; AAMI/ISO 81060-2 requires within 5 mmHg."
)

MODEL_IMPORTS = "import numpy, scipy, onnxruntime"


@dataclass(frozen=True)
class PatientRecord:
    name: str
    age: int
    weight_kg: float
    height_cm: float
    gender: str


@dataclass(frozen=True)
class ExportResult:
    path: Path
    source_db: Path
    row_count: int


def parse_patient_record(values: dict[str, str]) -> PatientRecord:
    """Validate form values and return a normalized patient record."""

    name = values.get("name", "").strip()
    gender = values.get("gender", "").strip()

    if not name:
        raise ValueError("Patient name is required.")

    if not any(character.isalpha() for character in name):
        raise ValueError("Patient name must include letters.")

    if gender not in GENDERS:
        raise ValueError("Please choose a gender.")

    try:
        age = int(values.get("age", "").strip())
    except ValueError as exc:
        raise ValueError("Age must be a whole number.") from exc

    try:
        weight_kg = float(values.get("weight", "").strip())
    except ValueError as exc:
        raise ValueError("Weight must be a number.") from exc

    try:
        height_cm = float(values.get("height", "").strip())
    except ValueError as exc:
        raise ValueError("Height must be a number.") from exc

    if age <= 0 or age > 130:
        raise ValueError("Age must be between 1 and 130.")

    if weight_kg <= 0 or weight_kg > 700:
        raise ValueError("Weight must be between 0 and 700 kg.")

    if height_cm <= 0 or height_cm > 300:
        raise ValueError("Height must be between 0 and 300 cm.")

    return PatientRecord(
        name=name,
        age=age,
        weight_kg=round(weight_kg, 2),
        height_cm=round(height_cm, 2),
        gender=gender,
    )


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


def latest_bp_estimate_id() -> int:
    if not CURRENT_DB.exists():
        return 0

    try:
        with sqlite3.connect(f"file:{CURRENT_DB.resolve()}?mode=ro", uri=True) as conn:
            row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM bp_estimate").fetchone()
            return int(row[0] if row is not None else 0)
    except sqlite3.Error:
        # The table only exists once a gateway has initialised the database.
        return 0


def default_export_path() -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return EXPORT_DIR / f"patient_signal_{timestamp}.csv"


def existing_session_databases() -> set[Path]:
    return {path.resolve() for path in SESSIONS_DIR.glob("session_*.db")}


def newest_session_database(exclude: set[Path]) -> Path | None:
    candidates = [
        path
        for path in SESSIONS_DIR.glob("session_*.db")
        if path.resolve() not in exclude
    ]

    if not candidates:
        return None

    return max(candidates, key=lambda path: path.stat().st_mtime)


def current_session_max_sample_id() -> int:
    if not CURRENT_DB.exists():
        return 0

    try:
        with sqlite3.connect(f"file:{CURRENT_DB.resolve()}?mode=ro", uri=True) as conn:
            row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM sensor_data").fetchone()
            return int(row[0] if row is not None else 0)
    except sqlite3.Error:
        return 0


def export_signal_csv(
    record: PatientRecord,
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
            writer = csv.DictWriter(
                csv_file,
                fieldnames=[
                    "patient_name",
                    "age",
                    "weight_kg",
                    "height_cm",
                    "gender",
                    "sample_id",
                    "timestamp_seconds",
                    "ecg",
                    "ppg",
                    "source_database",
                    "exported_at",
                ],
            )
            writer.writeheader()

            for sample_id, timestamp, ecg, ppg in rows:
                writer.writerow(
                    {
                        "patient_name": record.name,
                        "age": record.age,
                        "weight_kg": f"{record.weight_kg:.2f}",
                        "height_cm": f"{record.height_cm:.2f}",
                        "gender": record.gender,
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


class PatientAcquisitionApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()

        self.title("Patient Signal Acquisition")
        self.geometry("980x900")
        self.minsize(780, 720)

        self.gateway_process: subprocess.Popen[str] | None = None
        self.sensor_process: subprocess.Popen[str] | None = None
        self.session_snapshot: set[Path] = set()
        self.session_start_sample_id = 0
        self.last_plot_sample_id = 0
        self.active_record: PatientRecord | None = None
        self.output_queue: queue.Queue[str] = queue.Queue()
        self.ecg_values: deque[float] = deque(maxlen=PLOT_WINDOW_SIZE)
        self.ppg_values: deque[float] = deque(maxlen=PLOT_WINDOW_SIZE)
        self.time_values: deque[float] = deque(maxlen=PLOT_WINDOW_SIZE)
        self.stopping = False

        self.name_var = tk.StringVar()
        self.age_var = tk.StringVar()
        self.weight_var = tk.StringVar()
        self.height_var = tk.StringVar()
        self.gender_var = tk.StringVar(value=GENDERS[0])
        self.port_var = tk.StringVar(value="1234")
        self.server_ip_var = tk.StringVar(value="127.0.0.1")
        self.calib_sbp_var = tk.StringVar()
        self.calib_dbp_var = tk.StringVar()
        self.launch_sensor_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Enter patient details, then start acquisition.")
        self.plot_status_var = tk.StringVar(value="Signal display is waiting for samples.")
        self.bp_value_var = tk.StringVar(value="--- / --- mmHg")
        self.bp_status_var = tk.StringVar(value="No estimate yet.")
        self.bp_warning_var = tk.StringVar(value="")
        self.form_controls: list[tk.Widget] = []

        self.last_bp_id = 0
        self.model_python: str | None = None
        self.model_python_checked = False

        self._build_styles()
        self._build_layout()
        self.after(200, self._poll_process_output)
        self.after(PLOT_REFRESH_MS, self._poll_signal_data)
        self.after(BP_REFRESH_MS, self._poll_bp_estimates)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        # Probing interpreters costs a second or two; keep it off the UI thread.
        threading.Thread(target=self._detect_model_python, daemon=True).start()

    def _build_styles(self) -> None:
        self.configure(bg="#f7f9fb")

        style = ttk.Style(self)
        style.configure("TFrame", background="#f7f9fb")
        style.configure("TLabel", background="#f7f9fb", font=("Sans", 10))
        style.configure("Title.TLabel", font=("Sans", 17, "bold"))
        style.configure("Section.TLabel", font=("Sans", 11, "bold"))
        style.configure("Status.TLabel", foreground="#43515c")
        style.configure("Accent.TButton", font=("Sans", 10, "bold"), padding=(12, 7))
        style.configure("Danger.TButton", font=("Sans", 10, "bold"), padding=(12, 7))
        style.configure("Reading.TLabel", font=("Sans", 26, "bold"), foreground="#1f2933")
        style.configure("Notice.TLabel", foreground="#7c5a12", font=("Sans", 9))
        style.configure("Warn.TLabel", foreground="#b91c1c", font=("Sans", 10, "bold"))

    def _build_layout(self) -> None:
        container = ttk.Frame(self, padding=22)
        container.pack(fill="both", expand=True)
        container.columnconfigure(1, weight=1)
        container.rowconfigure(16, weight=3)
        container.rowconfigure(17, weight=1)

        title = ttk.Label(container, text="Patient Signal Acquisition", style="Title.TLabel")
        title.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 18))

        patient_label = ttk.Label(container, text="Patient", style="Section.TLabel")
        patient_label.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 6))

        self._add_text_field(container, "Patient name", self.name_var, row=2)
        self._add_text_field(container, "Age", self.age_var, row=3)
        self._add_text_field(container, "Weight (kg)", self.weight_var, row=4)
        self._add_text_field(container, "Height (cm)", self.height_var, row=5)

        gender_label = ttk.Label(container, text="Gender")
        gender_label.grid(row=6, column=0, sticky="w", pady=6)

        self.gender_input = ttk.Combobox(
            container,
            textvariable=self.gender_var,
            values=GENDERS,
            state="readonly",
        )
        self.gender_input.grid(row=6, column=1, columnspan=2, sticky="ew", pady=6)

        acquisition_label = ttk.Label(container, text="Acquisition", style="Section.TLabel")
        acquisition_label.grid(row=7, column=0, columnspan=3, sticky="w", pady=(18, 6))

        self._add_text_field(container, "Gateway port", self.port_var, row=8)
        self._add_text_field(container, "Sensor server IP", self.server_ip_var, row=9)
        self._add_text_field(
            container, "Cuff reference SBP (mmHg)", self.calib_sbp_var, row=10
        )
        self._add_text_field(
            container, "Cuff reference DBP (mmHg)", self.calib_dbp_var, row=11
        )

        calib_hint = ttk.Label(
            container,
            text=(
                "The model predicts a change against one real cuff measurement. "
                "Leave both blank to fall back to the training-population mean, "
                "which roughly doubles the error."
            ),
            style="Notice.TLabel",
            wraplength=680,
        )
        calib_hint.grid(row=12, column=0, columnspan=3, sticky="w", pady=(0, 8))

        options = ttk.Frame(container)
        options.grid(row=13, column=0, columnspan=3, sticky="ew", pady=(4, 12))

        self.sensor_check = ttk.Checkbutton(
            options,
            text="Launch hardware sensor client",
            variable=self.launch_sensor_var,
        )
        self.sensor_check.grid(row=0, column=0, sticky="w", padx=(0, 18))

        self._build_bp_panel(container, row=14)

        signal_label = ttk.Label(container, text="Live Signal", style="Section.TLabel")
        signal_label.grid(row=15, column=0, sticky="w", pady=(0, 6))

        signal_status = ttk.Label(
            container,
            textvariable=self.plot_status_var,
            style="Status.TLabel",
        )
        signal_status.grid(row=15, column=1, columnspan=2, sticky="e", pady=(0, 6))

        self._build_signal_plot(container, row=16)

        self.log_text = tk.Text(
            container,
            height=7,
            wrap="word",
            state="disabled",
            bg="#ffffff",
            fg="#1f2933",
            relief="solid",
            borderwidth=1,
        )
        self.log_text.grid(row=17, column=0, columnspan=3, sticky="nsew", pady=(12, 12))

        button_bar = ttk.Frame(container)
        button_bar.grid(row=18, column=0, columnspan=3, sticky="ew", pady=(4, 10))
        button_bar.columnconfigure(1, weight=1)

        self.clear_button = ttk.Button(button_bar, text="Clear", command=self.clear_form)
        self.clear_button.grid(row=0, column=0, sticky="w")

        self.start_button = ttk.Button(
            button_bar,
            text="Start Acquisition",
            style="Accent.TButton",
            command=self.start_acquisition,
        )
        self.start_button.grid(row=0, column=2, sticky="e", padx=(0, 10))

        self.stop_button = ttk.Button(
            button_bar,
            text="Stop and Export Signal",
            style="Danger.TButton",
            command=self.stop_and_export,
            state="disabled",
        )
        self.stop_button.grid(row=0, column=3, sticky="e")

        status = ttk.Label(
            container,
            textvariable=self.status_var,
            style="Status.TLabel",
            wraplength=700,
        )
        status.grid(row=19, column=0, columnspan=3, sticky="ew")

    def _build_bp_panel(self, parent: ttk.Frame, row: int) -> None:
        panel = ttk.Frame(parent)
        panel.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(0, 14))
        panel.columnconfigure(1, weight=1)

        heading = ttk.Label(panel, text="Blood Pressure Estimate", style="Section.TLabel")
        heading.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))

        reading = ttk.Label(panel, textvariable=self.bp_value_var, style="Reading.TLabel")
        reading.grid(row=1, column=0, sticky="w", padx=(0, 20))

        detail = ttk.Label(panel, textvariable=self.bp_status_var, style="Status.TLabel")
        detail.grid(row=1, column=1, sticky="w")

        # Empty most of the time; it is the only thing that distinguishes a
        # trustworthy reading from a confident-looking wrong one.
        self.bp_warning_label = ttk.Label(
            panel,
            textvariable=self.bp_warning_var,
            style="Warn.TLabel",
            wraplength=680,
        )
        self.bp_warning_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        notice = ttk.Label(
            panel,
            text=ACCURACY_NOTICE,
            style="Notice.TLabel",
            wraplength=680,
        )
        notice.grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def _build_signal_plot(self, parent: ttk.Frame, row: int) -> None:
        self.signal_canvas = tk.Canvas(
            parent,
            height=320,
            bg="#ffffff",
            highlightthickness=1,
            highlightbackground="#cbd5e1",
        )
        self.signal_canvas.grid(
            row=row,
            column=0,
            columnspan=3,
            sticky="nsew",
        )
        self.signal_canvas.bind("<Configure>", lambda _event: self._redraw_signal_plot())
        self._redraw_signal_plot()

    def _add_text_field(
        self,
        parent: ttk.Frame,
        label: str,
        variable: tk.StringVar,
        row: int,
    ) -> None:
        field_label = ttk.Label(parent, text=label)
        field_label.grid(row=row, column=0, sticky="w", pady=6)

        field = ttk.Entry(parent, textvariable=variable)
        field.grid(row=row, column=1, columnspan=2, sticky="ew", pady=6)
        self.form_controls.append(field)

    def form_values(self) -> dict[str, str]:
        return {
            "name": self.name_var.get(),
            "age": self.age_var.get(),
            "weight": self.weight_var.get(),
            "height": self.height_var.get(),
            "gender": self.gender_var.get(),
        }

    def set_form_state(self, state: str) -> None:
        widgets = (
            self.clear_button,
            self.gender_input,
            self.sensor_check,
            *self.form_controls,
        )

        for widget in widgets:
            widget.configure(state=state)

    def clear_form(self) -> None:
        if self.is_acquiring():
            return

        self.name_var.set("")
        self.age_var.set("")
        self.weight_var.set("")
        self.height_var.set("")
        self.gender_var.set(GENDERS[0])
        self.calib_sbp_var.set("")
        self.calib_dbp_var.set("")
        self.last_plot_sample_id = 0
        self.status_var.set("Form cleared.")
        self.plot_status_var.set("Signal display is waiting for samples.")
        self._clear_log()
        self._clear_signal_data()
        self._clear_bp_reading()

    def start_acquisition(self) -> None:
        if self.is_acquiring():
            return

        try:
            self.active_record = parse_patient_record(self.form_values())
            port = parse_port(self.port_var.get())
            calibration = parse_calibration(
                self.calib_sbp_var.get(), self.calib_dbp_var.get()
            )
        except ValueError as exc:
            messagebox.showerror("Invalid acquisition setup", str(exc))
            self.status_var.set(str(exc))
            return

        if not GATEWAY_BIN.exists():
            messagebox.showerror(
                "Gateway not built",
                f"{GATEWAY_BIN} was not found. {BUILD_HINT}",
            )
            self.status_var.set(BUILD_HINT)
            return

        if self.launch_sensor_var.get() and not SENSOR_BIN.exists():
            messagebox.showerror(
                "Sensor client not built",
                f"{SENSOR_BIN} was not found. {BUILD_HINT}",
            )
            self.status_var.set(BUILD_HINT)
            return

        self.session_snapshot = existing_session_databases()
        self.session_start_sample_id = current_session_max_sample_id()
        self.last_plot_sample_id = self.session_start_sample_id
        self.last_bp_id = latest_bp_estimate_id()
        self.stopping = False
        self._clear_log()
        self._clear_signal_data()
        self._clear_bp_reading()

        try:
            self.gateway_process = self._start_process(
                "gateway",
                [str(GATEWAY_BIN), str(port)],
                env=self._gateway_environment(calibration),
            )
        except OSError as exc:
            messagebox.showerror("Cannot start gateway", str(exc))
            self.status_var.set("Could not start gateway.")
            self.gateway_process = None
            return

        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.set_form_state("disabled")
        self.status_var.set("Gateway started. Waiting for sensor connection...")
        self.plot_status_var.set("Waiting for ECG/PPG samples...")
        self._append_log(f"Gateway started on port {port}.")

        if calibration is None:
            self._append_log(
                "No cuff reference given: estimates will use the training-population "
                "mean and be tagged 'population'."
            )
        else:
            self._append_log(
                f"Cuff reference: SBP {calibration[0]:.0f} / DBP {calibration[1]:.0f} mmHg."
            )

        if self.launch_sensor_var.get():
            self.after(2000, lambda: self._start_sensor(port))

    def _start_sensor(self, port: int) -> None:
        if not self.is_acquiring() or self.sensor_process is not None:
            return

        try:
            self.sensor_process = self._start_process(
                "sensor",
                [str(SENSOR_BIN), self.server_ip_var.get().strip(), str(port)],
            )
        except OSError as exc:
            self._append_log(f"Could not start sensor client: {exc}")
            return

        self.status_var.set("Acquisition running. Click Stop and Export Signal when finished.")
        self._append_log("Hardware sensor client started.")

    def _detect_model_python(self) -> None:
        interpreter = find_model_python()
        self.model_python = interpreter
        self.model_python_checked = True

        if interpreter is None:
            message = (
                "No interpreter with numpy+scipy+onnxruntime found. Acquisition "
                "and storage work, but no SBP/DBP will be produced. "
                "Fix with: pip install numpy scipy onnxruntime"
            )
        else:
            message = f"Model interpreter: {interpreter}"

        self.output_queue.put(f"[gui] {message}")

        if interpreter is None:
            self.after(0, lambda: self.bp_status_var.set("Estimation unavailable."))
            self.after(0, lambda: self.bp_warning_var.set(
                "No interpreter with numpy+scipy+onnxruntime — no estimates."
            ))

    def _gateway_environment(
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

    def _start_process(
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
            target=self._read_process_output,
            args=(label, process),
            daemon=True,
        ).start()

        return process

    def _read_process_output(
        self,
        label: str,
        process: subprocess.Popen[str],
    ) -> None:
        if process.stdout is None:
            return

        for line in process.stdout:
            self.output_queue.put(f"[{label}] {line.rstrip()}")

        return_code = process.wait()
        self.output_queue.put(f"[{label}] exited with code {return_code}")

    def _poll_process_output(self) -> None:
        while True:
            try:
                line = self.output_queue.get_nowait()
            except queue.Empty:
                break

            self._append_log(line)

        if (
            self.gateway_process is not None
            and self.gateway_process.poll() is not None
            and not self.stopping
        ):
            self.stopping = True
            self.status_var.set("Gateway stopped unexpectedly. Cleaning up helper processes...")
            threading.Thread(target=self._cleanup_after_gateway_exit, daemon=True).start()

        self.after(200, self._poll_process_output)

    def _poll_signal_data(self) -> None:
        if self.is_acquiring() and not self.stopping:
            fetched = self._fetch_signal_samples()

            if fetched > 0:
                self._redraw_signal_plot()

        self.after(PLOT_REFRESH_MS, self._poll_signal_data)

    def _fetch_signal_samples(self) -> int:
        if not CURRENT_DB.exists():
            return 0

        try:
            with sqlite3.connect(
                f"file:{CURRENT_DB.resolve()}?mode=ro",
                uri=True,
                timeout=0.1,
            ) as conn:
                rows = conn.execute(
                    """
                    SELECT id, timestamp, ecg, ppg
                    FROM sensor_data
                    WHERE id > ?
                    ORDER BY id ASC
                    LIMIT ?
                    """,
                    (self.last_plot_sample_id, DB_POLL_LIMIT),
                ).fetchall()
        except sqlite3.Error:
            return 0

        for sample_id, timestamp, ecg, ppg in rows:
            try:
                x_value = float(timestamp)
            except (TypeError, ValueError):
                x_value = float(sample_id)

            self.time_values.append(x_value)
            self.ecg_values.append(float(ecg))
            self.ppg_values.append(float(ppg))
            self.last_plot_sample_id = int(sample_id)

        if rows:
            self.plot_status_var.set(
                f"Showing {len(self.ecg_values)} latest samples; "
                f"newest ID {self.last_plot_sample_id}."
            )

        return len(rows)

    def _poll_bp_estimates(self) -> None:
        if self.is_acquiring() and not self.stopping:
            self._fetch_bp_estimates()

        self.after(BP_REFRESH_MS, self._poll_bp_estimates)

    def _fetch_bp_estimates(self) -> None:
        if not CURRENT_DB.exists():
            return

        try:
            with sqlite3.connect(
                f"file:{CURRENT_DB.resolve()}?mode=ro",
                uri=True,
                timeout=0.1,
            ) as conn:
                rows = conn.execute(
                    """
                    SELECT id, timestamp, sbp, dbp, status
                    FROM bp_estimate
                    WHERE id > ?
                    ORDER BY id ASC
                    """,
                    (self.last_bp_id,),
                ).fetchall()
        except sqlite3.Error:
            # bp_estimate does not exist until a gateway has initialised the
            # database, and the writer may hold the lock. Both are transient.
            return

        for estimate_id, timestamp, sbp, dbp, status in rows:
            # The gateway already echoes each estimate to its stdout, which the
            # log pane shows; only the panel is updated here.
            self.last_bp_id = int(estimate_id)
            self._show_bp_reading(float(sbp), float(dbp), str(status), timestamp)

    def _show_bp_reading(
        self,
        sbp: float,
        dbp: float,
        status: str,
        timestamp: object,
    ) -> None:
        self.bp_value_var.set(f"{sbp:.0f} / {dbp:.0f} mmHg")

        # bp_estimate.timestamp is a wall-clock string, unlike sensor_data
        # where it is seconds since acquisition start.
        mode = "population" if status.startswith("population") else "calibrated"
        self.bp_status_var.set(f"{mode} · at {timestamp} · updated every 2 s")

        # Two independent reasons not to trust the number, and they can both
        # apply at once. Never let either one go unshown.
        warnings = []

        if status.endswith("_lowq"):
            warnings.append(
                "LOW SIGNAL QUALITY — do not trust this reading. Check the ECG "
                "electrodes and the PPG finger clip."
            )

        if mode == "population":
            warnings.append(
                "NOT CALIBRATED — this is the training-population mean, not this "
                "patient. Enter a cuff reference and restart acquisition."
            )

        self.bp_warning_var.set("  ".join(warnings))

    def _clear_bp_reading(self) -> None:
        self.bp_value_var.set("--- / --- mmHg")
        self.bp_warning_var.set("")

        if self.model_python_checked and self.model_python is None:
            self.bp_status_var.set("Estimation unavailable.")
            self.bp_warning_var.set(
                "No interpreter with numpy+scipy+onnxruntime — no estimates."
            )
        else:
            self.bp_status_var.set("Waiting for the first 10 s window...")

    def _clear_signal_data(self) -> None:
        self.time_values.clear()
        self.ecg_values.clear()
        self.ppg_values.clear()
        self._redraw_signal_plot()

    def _redraw_signal_plot(self) -> None:
        canvas = self.signal_canvas
        x_values = list(self.time_values)
        ecg_values = list(self.ecg_values)
        ppg_values = list(self.ppg_values)

        canvas.delete("all")

        if x_values:
            x_min = min(x_values)
            x_max = max(x_values)

            if x_min == x_max:
                x_max = x_min + 1.0
        else:
            x_min = 0.0
            x_max = 10.0

        width = max(canvas.winfo_width(), 320)
        height = max(canvas.winfo_height(), 260)
        left = 58
        right = 18
        top = 28
        bottom = 30
        gap = 38
        panel_height = max((height - top - bottom - gap) / 2, 80)
        plot_right = width - right

        ecg_bounds = (left, top, plot_right, top + panel_height)
        ppg_top = top + panel_height + gap
        ppg_bounds = (left, ppg_top, plot_right, ppg_top + panel_height)

        self._draw_signal_panel(
            canvas,
            ecg_bounds,
            "ECG",
            "#d83b3b",
            x_values,
            ecg_values,
            x_min,
            x_max,
        )
        self._draw_signal_panel(
            canvas,
            ppg_bounds,
            "PPG",
            "#1f8f5f",
            x_values,
            ppg_values,
            x_min,
            x_max,
        )

        canvas.create_text(
            (left + plot_right) / 2,
            height - 10,
            text="Time (s)",
            fill="#475569",
            font=("Sans", 9),
        )

    def _draw_signal_panel(
        self,
        canvas: tk.Canvas,
        bounds: tuple[float, float, float, float],
        title: str,
        color: str,
        x_values: list[float],
        y_values: list[float],
        x_min: float,
        x_max: float,
    ) -> None:
        x0, y0, x1, y1 = bounds
        y_min, y_max = self._value_limits(y_values)

        canvas.create_text(
            x0,
            y0 - 13,
            text=title,
            anchor="w",
            fill="#1f2933",
            font=("Sans", 10, "bold"),
        )
        canvas.create_text(
            x0 - 10,
            y0,
            text=f"{y_max:.2f}",
            anchor="e",
            fill="#64748b",
            font=("Sans", 8),
        )
        canvas.create_text(
            x0 - 10,
            y1,
            text=f"{y_min:.2f}",
            anchor="e",
            fill="#64748b",
            font=("Sans", 8),
        )
        canvas.create_rectangle(x0, y0, x1, y1, outline="#cbd5e1", width=1)

        for index in range(1, 5):
            grid_x = x0 + (x1 - x0) * index / 5
            canvas.create_line(grid_x, y0, grid_x, y1, fill="#e2e8f0")

        for index in range(1, 4):
            grid_y = y0 + (y1 - y0) * index / 4
            canvas.create_line(x0, grid_y, x1, grid_y, fill="#e2e8f0")

        if len(x_values) < 2 or len(y_values) < 2:
            if x_values and y_values:
                point_x, point_y = self._scale_signal_point(
                    x_values[-1],
                    y_values[-1],
                    bounds,
                    x_min,
                    x_max,
                    y_min,
                    y_max,
                )
                canvas.create_oval(
                    point_x - 3,
                    point_y - 3,
                    point_x + 3,
                    point_y + 3,
                    fill=color,
                    outline=color,
                )
            return

        points: list[float] = []
        for x_value, y_value in zip(x_values, y_values):
            point_x, point_y = self._scale_signal_point(
                x_value,
                y_value,
                bounds,
                x_min,
                x_max,
                y_min,
                y_max,
            )
            points.extend((point_x, point_y))

        canvas.create_line(*points, fill=color, width=2)

    def _scale_signal_point(
        self,
        x_value: float,
        y_value: float,
        bounds: tuple[float, float, float, float],
        x_min: float,
        x_max: float,
        y_min: float,
        y_max: float,
    ) -> tuple[float, float]:
        x0, y0, x1, y1 = bounds
        x_range = max(x_max - x_min, 1e-9)
        y_range = max(y_max - y_min, 1e-9)
        point_x = x0 + ((x_value - x_min) / x_range) * (x1 - x0)
        point_y = y1 - ((y_value - y_min) / y_range) * (y1 - y0)

        return point_x, point_y

    def _value_limits(self, values: list[float]) -> tuple[float, float]:
        if not values:
            return -1.0, 1.0

        y_min = min(values)
        y_max = max(values)
        margin = max((y_max - y_min) * 0.12, 0.05)

        if y_min == y_max:
            margin = max(abs(y_min) * 0.12, 0.05)

        return y_min - margin, y_max + margin

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _cleanup_after_gateway_exit(self) -> None:
        self._terminate_process(self.sensor_process, "sensor")
        self.after(0, self._finish_unexpected_gateway_exit)

    def _finish_unexpected_gateway_exit(self) -> None:
        self._reset_process_state()
        self.status_var.set("Gateway stopped unexpectedly. Start a new acquisition to retry.")

    def stop_and_export(self) -> None:
        if not self.is_acquiring() or self.active_record is None:
            return

        suggested_path = default_export_path()
        suggested_path.parent.mkdir(parents=True, exist_ok=True)

        destination = filedialog.asksaveasfilename(
            title="Export acquired signal",
            initialdir=str(suggested_path.parent),
            initialfile=suggested_path.name,
            defaultextension=".csv",
            filetypes=(("CSV files", "*.csv"), ("All files", "*.*")),
        )

        if not destination:
            self.status_var.set("Export canceled. Acquisition is still running.")
            return

        self.stopping = True
        self.stop_button.configure(state="disabled")
        self.status_var.set("Stopping acquisition and exporting signal data...")

        threading.Thread(
            target=self._stop_and_export_worker,
            args=(self.active_record, Path(destination)),
            daemon=True,
        ).start()

    def _stop_and_export_worker(self, record: PatientRecord, destination: Path) -> None:
        error: Exception | None = None
        result: ExportResult | None = None

        try:
            self._stop_processes()
            source_db = newest_session_database(self.session_snapshot)

            if source_db is None:
                raise RuntimeError("No exported session database was created.")

            result = export_signal_csv(
                record,
                source_db,
                destination,
                minimum_sample_id=self.session_start_sample_id,
            )
        except Exception as exc:
            error = exc

        self.after(0, lambda: self._finish_export(result, error))

    def _stop_processes(self) -> None:
        self._send_sigint(self.gateway_process)

        if self.gateway_process is not None:
            self._wait_or_terminate(self.gateway_process, "gateway", timeout=12)

        self._terminate_process(self.sensor_process, "sensor")

    def _send_sigint(self, process: subprocess.Popen[str] | None) -> None:
        if process is None or process.poll() is not None:
            return

        try:
            os.killpg(process.pid, signal.SIGINT)
            self.output_queue.put("[gui] Sent SIGINT to gateway.")
        except ProcessLookupError:
            pass

    def _wait_or_terminate(
        self,
        process: subprocess.Popen[str],
        label: str,
        timeout: int,
    ) -> None:
        try:
            process.wait(timeout=timeout)
            return
        except subprocess.TimeoutExpired:
            self.output_queue.put(f"[gui] {label} did not stop in time; terminating.")

        self._terminate_process(process, label)

    def _terminate_process(
        self,
        process: subprocess.Popen[str] | None,
        label: str,
    ) -> None:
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
                self.output_queue.put(f"[gui] Forced {label} process to stop.")
            except ProcessLookupError:
                pass
            process.wait(timeout=5)

    def _finish_export(
        self,
        result: ExportResult | None,
        error: Exception | None,
    ) -> None:
        self._reset_process_state()

        if error is not None:
            messagebox.showerror("Export failed", str(error))
            self.status_var.set("Export failed.")
            return

        if result is None:
            self.status_var.set("Export failed.")
            return

        self.status_var.set(f"Exported {result.row_count} signal rows to {result.path}")
        self._append_log(f"Signal CSV exported: {result.path}")
        self._append_log(f"Source session database: {result.source_db}")
        messagebox.showinfo(
            "Export complete",
            f"Exported {result.row_count} signal rows to:\n{result.path}",
        )

    def _reset_process_state(self) -> None:
        self.gateway_process = None
        self.sensor_process = None
        self.active_record = None
        self.stopping = False
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.set_form_state("normal")
        self.gender_input.configure(state="readonly")

    def is_acquiring(self) -> bool:
        return self.gateway_process is not None and self.gateway_process.poll() is None

    def on_close(self) -> None:
        if self.is_acquiring():
            if not messagebox.askyesno(
                "Acquisition running",
                "Acquisition is still running. Stop without exporting and close?",
            ):
                return

            self.stopping = True
            self._stop_processes()

        self.destroy()


def main() -> None:
    app = PatientAcquisitionApp()
    app.mainloop()


if __name__ == "__main__":
    main()
