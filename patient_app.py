import os
import sqlite3
import signal
import subprocess
import threading
import time
import tkinter as tk
from collections import deque
from pathlib import Path
from tkinter import messagebox, ttk


APP_DIR = Path(__file__).resolve().parent
DEFAULT_PORT = "1234"
WINDOW_SIZE = 500
PLOT_REFRESH_MS = 100
DB_FETCH_LIMIT = 250


class PatientApp(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("Blood Pressure Monitoring")
        self.geometry("1180x760")
        self.minsize(980, 640)

        self.processes = {}
        self.log_queue = []
        self.log_lock = threading.Lock()
        self.ecg_buf = deque(maxlen=WINDOW_SIZE)
        self.ppg_buf = deque(maxlen=WINDOW_SIZE)
        self.last_sample_id = 0
        self.last_plot_error = ""

        self.patient_name = tk.StringVar()
        self.age = tk.StringVar()
        self.gender = tk.StringVar(value="Nam")
        self.weight = tk.StringVar()
        self.height = tk.StringVar()
        self.port = tk.StringVar(value=DEFAULT_PORT)
        self.status = tk.StringVar(value="Ready")
        self.saved_samples = tk.StringVar(value="Đã lưu: 0 mẫu")
        self.wave_status = tk.StringVar(value="Chưa bắt đầu đo")
        self.last_session_file = None

        self._build_ui()
        self.after(150, self._flush_logs)
        self.after(PLOT_REFRESH_MS, self._refresh_waveforms)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        style = ttk.Style(self)
        style.configure("TFrame", padding=0)
        style.configure("Title.TLabel", font=("TkDefaultFont", 18, "bold"))
        style.configure("Status.TLabel", font=("TkDefaultFont", 10, "bold"))

        root = ttk.Frame(self, padding=20)
        root.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(root)
        header.pack(fill=tk.X)

        ttk.Label(header,
                  text="Blood Pressure Monitoring",
                  style="Title.TLabel").pack(side=tk.LEFT)
        ttk.Label(header,
                  textvariable=self.status,
                  style="Status.TLabel").pack(side=tk.RIGHT)

        content = ttk.Frame(root)
        content.pack(fill=tk.BOTH, expand=True, pady=(20, 0))
        content.columnconfigure(0, weight=0)
        content.columnconfigure(1, weight=1)
        content.rowconfigure(0, weight=1)

        form = ttk.LabelFrame(content, text="Thông tin bệnh nhân", padding=16)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 18))

        self._entry(form, "Tên bệnh nhân", self.patient_name, 0)
        self._entry(form, "Tuổi", self.age, 1)

        ttk.Label(form, text="Giới tính").grid(row=2, column=0, sticky="w", pady=8)
        gender_box = ttk.Combobox(form,
                                  textvariable=self.gender,
                                  values=("Nam", "Nữ", "Khác"),
                                  state="readonly",
                                  width=24)
        gender_box.grid(row=2, column=1, sticky="ew", pady=8)

        self._entry(form, "Cân nặng (kg)", self.weight, 3)
        self._entry(form, "Chiều cao (cm)", self.height, 4)
        self._entry(form, "Cổng TCP", self.port, 5)

        controls = ttk.Frame(form)
        controls.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(18, 0))
        controls.columnconfigure((0, 1), weight=1)

        self.start_button = ttk.Button(controls,
                                       text="Start",
                                       command=self.start_monitoring)
        self.start_button.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.stop_button = ttk.Button(controls,
                                      text="Stop",
                                      command=self.stop_monitoring,
                                      state=tk.DISABLED)
        self.stop_button.grid(row=0, column=1, sticky="ew")

        self.build_button = ttk.Button(form,
                                       text="Build lại chương trình",
                                       command=self.build_project)
        self.build_button.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(10, 0))

        self.test_wave_button = ttk.Button(form,
                                           text="Test hiển thị sóng",
                                           command=self.test_waveform_display)
        self.test_wave_button.grid(row=8,
                                   column=0,
                                   columnspan=2,
                                   sticky="ew",
                                   pady=(10, 0))

        ttk.Label(form,
                  textvariable=self.saved_samples,
                  style="Status.TLabel").grid(row=9,
                                              column=0,
                                              columnspan=2,
                                              sticky="ew",
                                              pady=(14, 0))

        form.columnconfigure(1, weight=1)

        right = ttk.Frame(content)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(1, weight=3)
        right.rowconfigure(3, weight=2)
        right.columnconfigure(0, weight=1)

        wave_header = ttk.Frame(right)
        wave_header.grid(row=0, column=0, sticky="ew")
        wave_header.columnconfigure(1, weight=1)

        ttk.Label(wave_header, text="Tín hiệu ECG / PPG").grid(row=0,
                                                               column=0,
                                                               sticky="w")
        ttk.Label(wave_header,
                  textvariable=self.wave_status,
                  style="Status.TLabel").grid(row=0,
                                              column=1,
                                              sticky="e")

        plot_frame = ttk.Frame(right)
        plot_frame.grid(row=1, column=0, sticky="nsew", pady=(8, 16))
        plot_frame.rowconfigure(0, weight=1)
        plot_frame.rowconfigure(1, weight=1)
        plot_frame.columnconfigure(0, weight=1)

        self.ecg_canvas = self._create_wave_canvas(plot_frame, "ECG", "#d62728")
        self.ecg_canvas.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        self.ppg_canvas = self._create_wave_canvas(plot_frame, "PPG", "#2ca02c")
        self.ppg_canvas.grid(row=1, column=0, sticky="nsew")

        ttk.Label(right, text="Nhật ký chạy").grid(row=2, column=0, sticky="w")

        log_frame = ttk.Frame(right)
        log_frame.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)

        self.log_text = tk.Text(log_frame,
                                wrap=tk.WORD,
                                height=20,
                                bg="#101418",
                                fg="#f2f5f7",
                                insertbackground="#f2f5f7",
                                relief=tk.FLAT,
                                padx=12,
                                pady=12)
        self.log_text.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(log_frame,
                                  orient=tk.VERTICAL,
                                  command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)

    def _create_wave_canvas(self, parent, title, color):
        canvas = tk.Canvas(parent,
                           bg="white",
                           highlightthickness=1,
                           highlightbackground="#d7dce1")
        canvas.title = title
        canvas.wave_color = color
        return canvas

    def _entry(self, parent, label, variable, row):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=8)
        entry = ttk.Entry(parent, textvariable=variable, width=28)
        entry.grid(row=row, column=1, sticky="ew", pady=8)
        return entry

    def _append_log(self, message):
        timestamp = time.strftime("%H:%M:%S")

        with self.log_lock:
            self.log_queue.append(f"[{timestamp}] {message}")

    def _flush_logs(self):
        with self.log_lock:
            items = self.log_queue[:]
            self.log_queue.clear()

        if items:
            self.log_text.configure(state=tk.NORMAL)
            for item in items:
                self.log_text.insert(tk.END, item + "\n")
            self.log_text.see(tk.END)
            self.log_text.configure(state=tk.DISABLED)

        self.after(150, self._flush_logs)

    def _fetch_waveform_data(self):
        db_path = APP_DIR / "current_session.db"

        if not db_path.exists():
            self.wave_status.set("Chưa có database")
            return 0

        try:
            uri = f"file:{db_path}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=0.2)

            rows = conn.execute("""
                SELECT id, ecg, ppg
                FROM sensor_data
                WHERE id > ?
                ORDER BY id ASC
                LIMIT ?
            """, (self.last_sample_id, DB_FETCH_LIMIT)).fetchall()

            conn.close()
        except sqlite3.Error as exc:
            message = str(exc)

            self.wave_status.set("Chưa đọc được database")

            if message != self.last_plot_error:
                self._append_log(f"plot: {message}")
                self.last_plot_error = message

            return 0

        for sample_id, ecg, ppg in rows:
            self.ecg_buf.append(ecg)
            self.ppg_buf.append(ppg)
            self.last_sample_id = sample_id

        if rows:
            self.saved_samples.set(f"Đã lưu: {self.last_sample_id} mẫu")
            self.wave_status.set(f"Đang hiển thị {len(self.ecg_buf)} mẫu gần nhất")
            self.last_plot_error = ""
        elif self.last_sample_id == 0:
            self.wave_status.set("Đang chờ mẫu đầu tiên")

        return len(rows)

    def _refresh_waveforms(self):
        if "gateway" not in self.processes:
            self.after(PLOT_REFRESH_MS, self._refresh_waveforms)
            return

        fetched = self._fetch_waveform_data()

        if len(self.ecg_buf) >= 2 and len(self.ppg_buf) >= 2:
            self._draw_waveform(self.ecg_canvas, list(self.ecg_buf))
            self._draw_waveform(self.ppg_canvas, list(self.ppg_buf))
        elif "gateway" in self.processes and fetched == 0:
            self._draw_empty_waveform(self.ecg_canvas, "Waiting for ECG samples")
            self._draw_empty_waveform(self.ppg_canvas, "Waiting for PPG samples")

        self.after(PLOT_REFRESH_MS, self._refresh_waveforms)

    def _draw_waveform(self, canvas, data):
        width = max(canvas.winfo_width(), 10)
        height = max(canvas.winfo_height(), 10)
        padding_left = 48
        padding_right = 12
        padding_top = 26
        padding_bottom = 22
        plot_width = max(width - padding_left - padding_right, 1)
        plot_height = max(height - padding_top - padding_bottom, 1)
        minimum = min(data)
        maximum = max(data)

        if minimum == maximum:
            margin = 0.5
        else:
            margin = max((maximum - minimum) * 0.15, 0.05)

        y_min = minimum - margin
        y_max = maximum + margin
        y_range = y_max - y_min

        canvas.delete("all")
        canvas.create_text(padding_left,
                           12,
                           text=canvas.title,
                           fill=canvas.wave_color,
                           anchor="w",
                           font=("TkDefaultFont", 10, "bold"))

        top = padding_top
        bottom = padding_top + plot_height
        left = padding_left
        right = padding_left + plot_width

        for i in range(5):
            y = top + plot_height * i / 4
            canvas.create_line(left, y, right, y, fill="#e6e8eb")

        canvas.create_line(left, top, left, bottom, fill="#9aa3ad")
        canvas.create_line(left, bottom, right, bottom, fill="#9aa3ad")
        canvas.create_text(6,
                           top,
                           text=f"{y_max:.3f}",
                           fill="#4b5563",
                           anchor="nw",
                           font=("TkDefaultFont", 8))
        canvas.create_text(6,
                           bottom - 12,
                           text=f"{y_min:.3f}",
                           fill="#4b5563",
                           anchor="nw",
                           font=("TkDefaultFont", 8))

        if len(data) < 2:
            return

        points = []
        count = len(data)

        for index, value in enumerate(data):
            x = left + plot_width * index / (count - 1)
            y = bottom - ((value - y_min) / y_range) * plot_height
            points.extend((x, y))

        canvas.create_line(points,
                           fill=canvas.wave_color,
                           width=1.5,
                           smooth=True)

    def _reset_waveforms(self):
        self.ecg_buf.clear()
        self.ppg_buf.clear()
        self.last_sample_id = 0
        self.saved_samples.set("Đã lưu: 0 mẫu")
        self.wave_status.set("Đang chờ dữ liệu")
        self._draw_empty_waveform(self.ecg_canvas, "Waiting for ECG samples")
        self._draw_empty_waveform(self.ppg_canvas, "Waiting for PPG samples")

    def _latest_session_file(self):
        sessions_dir = APP_DIR / "sessions"

        if not sessions_dir.exists():
            return None

        session_files = list(sessions_dir.glob("session_*.db"))

        if not session_files:
            return None

        return max(session_files, key=lambda path: path.stat().st_mtime)

    def _draw_empty_waveform(self, canvas, message="Waiting for data"):
        canvas.delete("all")
        canvas.create_text(12,
                           12,
                           text=canvas.title,
                           fill=canvas.wave_color,
                           anchor="nw",
                           font=("TkDefaultFont", 10, "bold"))
        canvas.create_text(canvas.winfo_width() / 2,
                           canvas.winfo_height() / 2,
                           text=message,
                           fill="#6b7280",
                           anchor="center")

    def test_waveform_display(self):
        self.ecg_buf.clear()
        self.ppg_buf.clear()

        for index in range(WINDOW_SIZE):
            t = index / 20.0
            ecg = 0.8 * self._triangle_wave(t) + 0.12 * self._triangle_wave(t * 4.5)
            ppg = 0.55 * self._triangle_wave(t * 0.6 + 0.25) + 0.08 * self._triangle_wave(t * 1.7)
            self.ecg_buf.append(ecg)
            self.ppg_buf.append(ppg)

        self._draw_waveform(self.ecg_canvas, list(self.ecg_buf))
        self._draw_waveform(self.ppg_canvas, list(self.ppg_buf))
        self.wave_status.set("Đang hiển thị sóng test")
        self._append_log("Waveform display test rendered.")

    def _triangle_wave(self, value):
        phase = value - int(value)

        if phase < 0.25:
            return phase * 4
        if phase < 0.75:
            return 2 - phase * 4

        return phase * 4 - 4

    def _validate_form(self):
        name = self.patient_name.get().strip()

        if not name:
            messagebox.showerror("Thiếu thông tin", "Vui lòng nhập tên bệnh nhân.")
            return None

        fields = {
            "Tuổi": self.age.get().strip(),
            "Cân nặng": self.weight.get().strip(),
            "Chiều cao": self.height.get().strip(),
            "Cổng TCP": self.port.get().strip(),
        }

        try:
            if fields["Tuổi"]:
                age = int(fields["Tuổi"])
                if age <= 0 or age > 130:
                    raise ValueError

            for label in ("Cân nặng", "Chiều cao"):
                if fields[label]:
                    value = float(fields[label])
                    if value <= 0:
                        raise ValueError

            port = int(fields["Cổng TCP"])
            if port <= 0 or port > 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("Sai định dạng",
                                 "Tuổi, cân nặng, chiều cao và cổng TCP phải là số hợp lệ.")
            return None

        return {
            "BP_PATIENT_NAME": name,
            "BP_PATIENT_AGE": fields["Tuổi"],
            "BP_PATIENT_GENDER": self.gender.get().strip(),
            "BP_PATIENT_WEIGHT_KG": fields["Cân nặng"],
            "BP_PATIENT_HEIGHT_CM": fields["Chiều cao"],
        }

    def build_project(self):
        self.build_button.configure(state=tk.DISABLED)
        self._append_log("Building project...")

        def worker():
            rc = self._run_command(("make",), "build")

            if rc == 0:
                self._append_log("Build complete.")
            else:
                self._append_log("Build failed.")

            self.after(0, lambda: self.build_button.configure(state=tk.NORMAL))

        threading.Thread(target=worker, daemon=True).start()

    def start_monitoring(self):
        if self.processes:
            return

        env_values = self._validate_form()

        if env_values is None:
            return

        sensor_app = APP_DIR / "sensor_app"
        sensor = APP_DIR / "sensor"

        if not sensor_app.exists() or not sensor.exists():
            if not messagebox.askyesno("Chưa build",
                                       "Chưa thấy sensor_app hoặc sensor. Build ngay bây giờ?"):
                return

            self.build_project()
            return

        self.start_button.configure(state=tk.DISABLED)
        self.stop_button.configure(state=tk.DISABLED)
        self.status.set("Starting")
        self._reset_waveforms()
        self._append_log("New recording session started.")

        port = self.port.get().strip()

        threading.Thread(target=self._start_processes,
                         args=(env_values, port, sensor_app, sensor),
                         daemon=True).start()

    def _start_processes(self, env_values, port, sensor_app, sensor):
        env = os.environ.copy()
        env.update(env_values)

        try:
            self._append_log("Starting gateway...")
            gateway = self._spawn(("setsid", str(sensor_app), port),
                                  "gateway",
                                  env=env)
            self.processes["gateway"] = gateway

            time.sleep(1.0)

            self._append_log("Starting sensor...")
            sensor_proc = self._spawn(("setsid", str(sensor), "127.0.0.1", port),
                                      "sensor",
                                      env=env)
            self.processes["sensor"] = sensor_proc
        except OSError as exc:
            self.after(0, lambda: messagebox.showerror("Không chạy được", str(exc)))
            self.after(0, self.stop_monitoring)
            return

        self.after(0, self._set_running_state)
        self._append_log("Monitoring started.")

    def _set_running_state(self):
        self.status.set("Running")
        self.start_button.configure(state=tk.DISABLED)
        self.stop_button.configure(state=tk.NORMAL)

    def stop_monitoring(self):
        if not self.processes:
            return

        self._append_log("Stopping monitoring...")
        previous_session = self._latest_session_file()

        sensor_proc = self.processes.get("sensor")

        if sensor_proc and sensor_proc.poll() is None:
            try:
                os.killpg(os.getpgid(sensor_proc.pid), signal.SIGTERM)
            except OSError:
                sensor_proc.terminate()

            try:
                sensor_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                sensor_proc.kill()

        gateway = self.processes.get("gateway")

        if gateway and gateway.poll() is None:
            try:
                os.killpg(os.getpgid(gateway.pid), signal.SIGINT)
            except OSError:
                gateway.send_signal(signal.SIGINT)

            try:
                gateway.wait(timeout=8)
            except subprocess.TimeoutExpired:
                gateway.kill()

        self.processes.clear()
        self.status.set("Ready")
        self.start_button.configure(state=tk.NORMAL)
        self.stop_button.configure(state=tk.DISABLED)
        self._report_saved_session(previous_session)
        self._append_log("Monitoring stopped.")

    def _report_saved_session(self, previous_session):
        session_file = self._latest_session_file()

        if session_file is None:
            self._append_log("No exported session file found.")
            return

        if previous_session is not None and session_file == previous_session:
            self._append_log("No new session export detected.")
            return

        sample_count = self._count_session_samples(session_file)

        if sample_count is None:
            self._append_log(f"Session saved: {session_file}")
            return

        self.saved_samples.set(f"Đã lưu: {sample_count} mẫu")
        self.last_session_file = session_file
        self._append_log(f"Session saved: {session_file} ({sample_count} samples)")

    def _count_session_samples(self, session_file):
        try:
            conn = sqlite3.connect(session_file)
            count = conn.execute("SELECT COUNT(*) FROM sensor_data").fetchone()[0]
            conn.close()
        except sqlite3.Error as exc:
            self._append_log(f"count: {exc}")
            return None

        return count

    def _spawn(self, command, name, env=None):
        proc = subprocess.Popen(command,
                                cwd=APP_DIR,
                                env=env,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT,
                                text=True,
                                bufsize=1)

        threading.Thread(target=self._read_process_output,
                         args=(name, proc),
                         daemon=True).start()

        return proc

    def _read_process_output(self, name, proc):
        if proc.stdout is None:
            return

        for line in proc.stdout:
            self._append_log(f"{name}: {line.rstrip()}")

    def _run_command(self, command, name):
        proc = self._spawn(command, name)
        return proc.wait()

    def _on_close(self):
        self.stop_monitoring()
        self.destroy()


if __name__ == "__main__":
    app = PatientApp()
    app.mainloop()
