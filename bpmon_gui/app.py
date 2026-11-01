"""Main window for the PyQt5 blood-pressure GUI.

Follows the layout of design/figma_App.tsx: a 180 px sidebar, a top bar, and
three pages (Dashboard, History, Record). The mockup's fake readings and
animated waveforms are replaced by the real pipeline — bin/gateway writes
current_session.db, and this reads sensor_data and bp_estimate from it.

PPG is the only input signal: there is one waveform, the pulse rate comes from
it, and the model's refusals (bad PPG, calibration pending or failed) are read
from the service's notices in the process output.
"""

from __future__ import annotations

import os
import queue
import re
import sqlite3
import sys
import threading
from collections import deque
from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from bpmon_shared.core import (
    ACCURACY_NOTICE,
    AcquisitionController,
    CATEGORY_RANGES,
    Estimate,
    ModelNotice,
    ECG_BAND,
    PPG_BAND,
    SAMPLE_RATE_HZ,
    classify,
    current_session_max_sample_id,
    discard_session_files,
    default_export_path,
    estimate_pulse_rate,
    existing_session_databases,
    export_estimates_csv,
    export_signal_csv,
    fetch_estimates,
    fetch_samples,
    find_model_python,
    latest_bp_estimate_id,
    newest_session_database,
    parse_calibration,
    parse_model_notice,
    parse_port,
    save_session_metadata,
    session_summary,
)
from .widgets import (
    Badge,
    Card,
    GaugeDial,
    StatPill,
    StatusDot,
    TrendChart,
    WaveformView,
    muted_label,
    section_label,
)

SAMPLE_POLL_MS = 250
ESTIMATE_POLL_MS = 200
OUTPUT_POLL_MS = 200
CLOCK_POLL_MS = 1000
# The gateway's banner once its socket listens; the sensor can connect from
# then on (the kernel queues the connection until the gateway accepts it).
GATEWAY_READY_MARKER = "Gateway listening on port"
SENSOR_START_FALLBACK_MS = 5000
SAMPLE_BATCH = 300
WAVEFORM_CAPACITY = 500
PULSE_WINDOW = int(SAMPLE_RATE_HZ * 8)
# An ECG lead that is off, or the PPG-only IIO sensor (ECG sent as 0.0), gives
# a flat line; autoscaling would stretch the noise to fill the card and look
# like a signal. Below this peak-to-peak span over the last 2 s the card says
# "no signal" instead.
ECG_MIN_SPAN_V = 0.05
ECG_CHECK_WINDOW = int(SAMPLE_RATE_HZ * 2)
AVERAGE_WINDOW = 7
TREND_WINDOW = 14


class WaveformCard(Card):
    """A labelled waveform panel, matching the design's WaveformCanvas."""

    def __init__(self, title: str, color: str, band: str) -> None:
        super().__init__(padding=12)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)

        self.dot = StatusDot(color, 6)
        label = QLabel(title.upper())
        label.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 11px;"
            f" letter-spacing: 2px; color: {theme.muted(0.6)};"
        )

        self.rate = muted_label("--")
        self.live = Badge("LIVE", color)

        header.addWidget(self.dot)
        header.addWidget(label)
        header.addStretch(1)
        header.addWidget(self.rate)
        header.addWidget(self.live)

        self.view = WaveformView(color, WAVEFORM_CAPACITY)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        for text in (f"{SAMPLE_RATE_HZ:.0f} Hz", band, "conditioned"):
            item = QLabel(text)
            item.setStyleSheet(
                f"font-family: '{theme.FONT_MONO}'; font-size: 10px; color: {theme.muted(0.25)};"
            )
            footer.addWidget(item)
            footer.addStretch(1)

        self.body.addLayout(header)
        self.body.addWidget(self.view, 1)
        self.body.addLayout(footer)


ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
# onnxruntime probes for a GPU at import, before the service can lower its log
# level, and warns on every start of a board that has none. It is harmless.
LOG_NOISE = ("GPU device discovery failed",)


def clean_log_line(line: str) -> str | None:
    """The process-log text for one line of child output, or None to hide it."""
    line = ANSI_ESCAPE.sub("", line).rstrip()
    if any(noise in line for noise in LOG_NOISE):
        return None
    # Nothing left but the "[gateway]"-style source prefix.
    if not line or re.fullmatch(r"\[\w+\]", line):
        return None
    return line


class MainWindow(QMainWindow):
    def __init__(self, calibration: tuple[float, float] | None = None) -> None:
        super().__init__()

        self.setWindowTitle("BP Monitor")
        self.resize(1180, 760)
        # Fits the 7-inch 1024x600 panel the device ships with.
        self.setMinimumSize(1000, 580)

        self.controller = AcquisitionController(self._queue_output)
        self.output_queue: queue.Queue[str] = queue.Queue()
        self.estimates: list[Estimate] = []
        self.active_calibration: tuple[float, float] | None = None
        self.session_started_at = ""
        self.session_snapshot: set[Path] = set()
        self.session_start_sample_id = 0
        self.last_sample_id = 0
        self.last_estimate_id = 0
        self.ppg_history: deque[float] = deque(maxlen=PULSE_WINDOW)
        self.ecg_recent: deque[float] = deque(maxlen=ECG_CHECK_WINDOW)
        # Latest believable pulse rate, and the one current when each estimate
        # arrived: SYS, DIA and BPM change together, once per estimate.
        self.pulse_rate: float | None = None
        self.estimate_bpm: dict[int, float] = {}
        self.model_notice: ModelNotice | None = None
        self.model_python_checked = False
        self.stopping = False
        # Port whose sensor client starts once the gateway reports it is
        # listening; tagged with the session so a stale fallback timer from a
        # previous Start cannot launch a sensor into the next one.
        self.pending_sensor_port: int | None = None
        self.session_token = 0

        self._build_ui()

        if calibration is not None:
            self.calib_sbp.setText(f"{calibration[0]:g}")
            self.calib_dbp.setText(f"{calibration[1]:g}")

        self._tick_clock()
        self._start_timers()

        threading.Thread(target=self._detect_model_python, daemon=True).start()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_sidebar())
        layout.addWidget(self._build_main(), 1)

        self.setCentralWidget(root)

    def _build_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(180)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame()
        header.setObjectName("sidebarHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(16, 18, 16, 14)
        header_layout.setSpacing(2)

        logo_row = QHBoxLayout()
        logo_row.setSpacing(10)
        heart = QLabel("♥")
        heart.setFixedSize(28, 28)
        heart.setAlignment(Qt.AlignCenter)
        heart.setStyleSheet(
            f"background: {theme.tint(theme.CRIMSON, 0.15)};"
            f" border: 1px solid {theme.tint(theme.CRIMSON, 0.3)};"
            f" border-radius: 8px; color: {theme.CRIMSON}; font-size: 13px;"
        )
        name = QLabel("BP Monitor")
        name.setObjectName("logoText")
        logo_row.addWidget(heart)
        logo_row.addWidget(name)
        logo_row.addStretch(1)

        self.clock_label = QLabel("--:--")
        self.clock_label.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 12px; color: {theme.muted(0.3)};"
        )
        self.date_label = QLabel("")
        self.date_label.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 10px; color: {theme.muted(0.25)};"
        )

        header_layout.addLayout(logo_row)
        header_layout.addSpacing(8)
        header_layout.addWidget(self.clock_label)
        header_layout.addWidget(self.date_label)

        nav = QVBoxLayout()
        nav.setContentsMargins(12, 16, 12, 0)
        nav.setSpacing(4)

        self.nav_buttons: list[QPushButton] = []
        for index, (icon, label) in enumerate(
            (("◆", "Dashboard"), ("≡", "History"), ("+", "Record"))
        ):
            button = QPushButton(f"  {icon}   {label}")
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked, i=index: self._show_page(i))
            nav.addWidget(button)
            self.nav_buttons.append(button)

        self.nav_buttons[0].setChecked(True)

        footer = QVBoxLayout()
        footer.setContentsMargins(12, 0, 12, 18)
        footer.setSpacing(8)

        self.category_card = QFrame()
        category_layout = QVBoxLayout(self.category_card)
        category_layout.setContentsMargins(10, 8, 10, 8)
        category_layout.setSpacing(1)
        self.category_label = QLabel("No reading")
        self.category_label.setAlignment(Qt.AlignCenter)
        self.category_detail = QLabel("Awaiting estimate")
        self.category_detail.setAlignment(Qt.AlignCenter)
        self.category_detail.setWordWrap(True)
        category_layout.addWidget(self.category_label)
        category_layout.addWidget(self.category_detail)
        self._apply_category(None)

        monitor_row = QHBoxLayout()
        monitor_row.setSpacing(6)
        self.monitor_dot = StatusDot(theme.muted(0.3), 6)
        self.monitor_dot.set_color("#4a6080")
        self.monitor_text = QLabel("Idle")
        self.monitor_text.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 10px; color: {theme.muted(0.3)};"
        )
        monitor_row.addWidget(self.monitor_dot)
        monitor_row.addWidget(self.monitor_text)
        monitor_row.addStretch(1)

        notice = QLabel(ACCURACY_NOTICE)
        notice.setWordWrap(True)
        notice.setStyleSheet(
            f"font-size: 9px; color: {theme.muted(0.35)}; line-height: 130%;"
        )

        footer.addWidget(self.category_card)
        footer.addLayout(monitor_row)
        footer.addWidget(notice)

        layout.addWidget(header)
        layout.addLayout(nav)
        layout.addStretch(1)
        layout.addLayout(footer)

        return sidebar

    def _build_main(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        top = QFrame()
        top.setObjectName("topBar")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(20, 12, 20, 12)
        top_layout.setSpacing(16)

        self.page_title = QLabel("PATIENT OVERVIEW")
        self.page_title.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 11px;"
            f" letter-spacing: 2px; color: {theme.muted(0.4)};"
        )
        self.last_reading_label = muted_label("no reading yet")
        self.live_badge = Badge("Idle", "#4a6080")

        top_layout.addWidget(self.page_title)
        top_layout.addStretch(1)
        top_layout.addWidget(self.last_reading_label)
        top_layout.addWidget(self.live_badge)

        self.warning_banner = QLabel("")
        self.warning_banner.setWordWrap(True)
        self.warning_banner.setVisible(False)
        self.warning_banner.setStyleSheet(
            f"background: {theme.tint(theme.CRIMSON, 0.12)};"
            f" border: 1px solid {theme.tint(theme.CRIMSON, 0.35)};"
            f" border-radius: 10px; padding: 9px 12px;"
            f" color: {theme.CRIMSON}; font-size: 12px; font-weight: 600;"
        )

        banner_wrap = QWidget()
        banner_layout = QVBoxLayout(banner_wrap)
        banner_layout.setContentsMargins(16, 12, 16, 0)
        banner_layout.setSpacing(0)
        banner_layout.addWidget(self.warning_banner)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_dashboard())
        self.pages.addWidget(self._build_history())
        self.pages.addWidget(self._build_record())

        layout.addWidget(top)
        layout.addWidget(banner_wrap)
        layout.addWidget(self.pages, 1)

        return container

    def _build_dashboard(self) -> QWidget:
        page = QWidget()
        layout = QGridLayout(page)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(14)
        layout.setColumnMinimumWidth(0, 240)
        layout.setColumnStretch(0, 0)
        layout.setColumnStretch(1, 1)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 6, 0)
        left.setSpacing(12)

        gauge_card = Card()
        gauge_card.body.addWidget(section_label("Latest"))
        self.gauge = GaugeDial()
        gauge_card.body.addWidget(self.gauge)

        readout = QHBoxLayout()
        readout.setSpacing(18)
        self.sys_value, sys_block = self._reading_block("SYS", theme.CRIMSON)
        self.dia_value, dia_block = self._reading_block("DIA", theme.BLUE_SOFT)
        self.bpm_value, bpm_block = self._reading_block("BPM", theme.SLATE_100)
        readout.addStretch(1)
        readout.addLayout(sys_block)
        readout.addLayout(dia_block)
        readout.addLayout(bpm_block)
        readout.addStretch(1)
        gauge_card.body.addLayout(readout)

        self.status_line = QLabel("No estimate yet")
        self.status_line.setAlignment(Qt.AlignCenter)
        self.status_line.setWordWrap(True)
        self.status_line.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 10px; color: {theme.muted(0.45)};"
        )
        gauge_card.body.addWidget(self.status_line)

        # Compact one-line rows so the whole column fits a 1024x600 screen;
        # the AHA ranges live on the History page.
        average_card = Card(padding=12)
        average_card.body.addWidget(section_label(f"Last {AVERAGE_WINDOW} estimates"))
        self.avg_sys = StatPill("Systolic", "mmHg", theme.CRIMSON, compact=True)
        self.avg_dia = StatPill("Diastolic", "mmHg", theme.BLUE_SOFT, compact=True)
        self.avg_bpm = StatPill("Pulse", "bpm", theme.EMERALD, compact=True)
        for pill in (self.avg_sys, self.avg_dia, self.avg_bpm):
            average_card.body.addWidget(pill)

        left.addWidget(gauge_card)
        left.addWidget(average_card)
        left.addStretch(1)

        right = QVBoxLayout()
        right.setSpacing(12)

        self.ecg_card = WaveformCard("ECG — Electrocardiogram", theme.EMERALD, ECG_BAND)
        self.ppg_card = WaveformCard("PPG — Plethysmogram", theme.BLUE_SOFT, PPG_BAND)

        trend_card = Card()
        trend_header = QHBoxLayout()
        trend_header.addWidget(section_label(f"Last {TREND_WINDOW} estimates"))
        trend_header.addStretch(1)
        for text, color in (("SYS", theme.CRIMSON), ("DIA", theme.BLUE_SOFT)):
            legend = QLabel(f"— {text}")
            legend.setStyleSheet(
                f"font-family: '{theme.FONT_MONO}'; font-size: 11px; color: {color};"
            )
            trend_header.addWidget(legend)
        trend_card.body.addLayout(trend_header)
        self.trend = TrendChart(TREND_WINDOW)
        trend_card.body.addWidget(self.trend, 1)

        right.addWidget(self.ecg_card, 2)
        right.addWidget(self.ppg_card, 2)
        right.addWidget(trend_card, 1)

        left_holder = QWidget()
        left_holder.setLayout(left)

        # The left column's cards have hard minimum heights (the dial alone is
        # 158 px). On a short window the grid would otherwise squeeze the card
        # below its minimumSizeHint, and Qt then draws the children on top of
        # each other — the dial's "/diastolic" landed on the SYS/DIA row.
        # Scrolling keeps every card at its natural size instead.
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setWidget(left_holder)
        left_scroll.setFixedWidth(240)

        right_holder = QWidget()
        right_holder.setLayout(right)

        layout.addWidget(left_scroll, 0, 0)
        layout.addWidget(right_holder, 0, 1)

        return page

    def _reading_block(self, caption: str, color: str) -> tuple[QLabel, QVBoxLayout]:
        block = QVBoxLayout()
        block.setSpacing(0)
        value = QLabel("--")
        value.setAlignment(Qt.AlignCenter)
        value.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 16px;"
            f" font-weight: 500; color: {color};"
        )
        label = QLabel(caption)
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 10px; color: {theme.muted(0.35)};"
        )
        block.addWidget(value)
        block.addWidget(label)
        return value, block

    def _build_history(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)

        ranges_card = Card(padding=12)
        ranges_card.body.addWidget(section_label("AHA ranges (SYS/DIA mmHg)"))
        # Name over range, so five fit side by side on a 1024 px screen.
        ranges_row = QHBoxLayout()
        ranges_row.setSpacing(12)
        for label, span, color in CATEGORY_RANGES:
            item = QGridLayout()
            item.setHorizontalSpacing(6)
            item.setVerticalSpacing(1)
            item.addWidget(StatusDot(color, 6), 0, 0)
            name = QLabel(label)
            name.setStyleSheet(f"font-size: 12px; color: {theme.SLATE_200};")
            value = QLabel(span)
            value.setStyleSheet(
                f"font-family: '{theme.FONT_MONO}'; font-size: 10px; color: {theme.muted(0.4)};"
            )
            item.addWidget(name, 0, 1)
            item.addWidget(value, 1, 1)
            ranges_row.addLayout(item, 1)
        ranges_card.body.addLayout(ranges_row)
        layout.addWidget(ranges_card)

        self.history_count = QLabel("0 ESTIMATES")
        self.history_count.setObjectName("sectionLabel")
        layout.addWidget(self.history_count)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        self.history_layout = QVBoxLayout(holder)
        self.history_layout.setContentsMargins(0, 0, 8, 0)
        self.history_layout.setSpacing(8)
        self.history_layout.addStretch(1)
        scroll.setWidget(holder)

        self.history_empty = QLabel(
            "No estimates yet. Start acquisition from the Record page. With a cuff "
            "reference the first one arrives once a clean 10 s PPG window has "
            "anchored it (about 20 s); without one, after the first clean window."
        )
        self.history_empty.setWordWrap(True)
        self.history_empty.setStyleSheet(f"color: {theme.muted(0.4)}; font-size: 12px;")
        self.history_layout.insertWidget(0, self.history_empty)

        layout.addWidget(scroll, 1)
        return page

    def _build_record(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(16, 14, 16, 16)
        outer.setSpacing(12)

        columns = QHBoxLayout()
        columns.setSpacing(14)

        form_card = Card(padding=14)
        form_card.setMaximumWidth(520)
        form_card.body.addWidget(section_label("Cuff reference"))

        calib_row = QHBoxLayout()
        calib_row.setSpacing(10)
        self.calib_sbp, sbp_block = self._inline_field("Systolic", "118")
        self.calib_dbp, dbp_block = self._inline_field("Diastolic", "76")
        calib_row.addLayout(sbp_block)
        calib_row.addLayout(dbp_block)
        form_card.body.addLayout(calib_row)

        calib_hint = QLabel(
            "One real cuff reading, taken just before Start; the first clean "
            "PPG window anchors it. Left blank, the model only reports the "
            "training-population mean, not this patient."
        )
        calib_hint.setWordWrap(True)
        calib_hint.setStyleSheet(f"font-size: 11px; color: {theme.muted(0.4)};")
        form_card.body.addWidget(calib_hint)

        form_card.body.addSpacing(6)
        form_card.body.addWidget(section_label("Acquisition"))

        network_row = QHBoxLayout()
        network_row.setSpacing(10)
        self.port_input, port_block = self._inline_field("Gateway port", "1234")
        self.port_input.setText("1234")
        self.host_input, host_block = self._inline_field("Sensor host", "127.0.0.1")
        self.host_input.setText("127.0.0.1")
        network_row.addLayout(port_block)
        network_row.addLayout(host_block)
        form_card.body.addLayout(network_row)

        self.simulate_check = QCheckBox("Use the simulated sensor (no ADS1115 needed)")
        form_card.body.addWidget(self.simulate_check)

        self.offset_check = QCheckBox(
            "Apply device offset (fitted on 2 people only)"
        )
        self.offset_check.setChecked(os.environ.get("BP_DEVICE_OFFSET", "").strip() == "1")
        form_card.body.addWidget(self.offset_check)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.start_button = QPushButton("Start Acquisition")
        self.start_button.setObjectName("primaryButton")
        self.start_button.setCursor(Qt.PointingHandCursor)
        self.start_button.clicked.connect(self.start_acquisition)

        self.stop_button = QPushButton("Stop and Export")
        self.stop_button.setObjectName("ghostButton")
        self.stop_button.setCursor(Qt.PointingHandCursor)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_and_export)

        self.discard_button = QPushButton("Stop and Discard")
        self.discard_button.setObjectName("ghostButton")
        self.discard_button.setCursor(Qt.PointingHandCursor)
        self.discard_button.setEnabled(False)
        self.discard_button.clicked.connect(self.stop_and_discard)

        # Always enabled: in --fullscreen there is no title bar to close from.
        self.quit_button = QPushButton("Quit Without Saving")
        self.quit_button.setObjectName("ghostButton")
        self.quit_button.setCursor(Qt.PointingHandCursor)
        self.quit_button.clicked.connect(self.quit_without_saving)

        # Start gets its own row: three buttons side by side clip their labels.
        form_card.body.addWidget(self.start_button)
        buttons.addWidget(self.stop_button, 1)
        buttons.addWidget(self.discard_button, 1)
        form_card.body.addLayout(buttons)
        form_card.body.addWidget(self.quit_button)

        self.form_error = QLabel("")
        self.form_error.setWordWrap(True)
        self.form_error.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 11px; color: {theme.CRIMSON};"
        )
        form_card.body.addWidget(self.form_error)
        form_card.body.addStretch(1)

        log_card = Card(padding=12)
        log_card.body.addWidget(section_label("Process log"))
        self.log_pane = QPlainTextEdit()
        self.log_pane.setObjectName("logPane")
        self.log_pane.setReadOnly(True)
        log_card.body.addWidget(self.log_pane, 1)

        columns.addWidget(form_card)
        columns.addWidget(log_card, 1)
        outer.addLayout(columns, 1)

        return page

    def _inline_field(self, label: str, placeholder: str) -> tuple[QLineEdit, QVBoxLayout]:
        block = QVBoxLayout()
        block.setSpacing(5)
        caption = QLabel(label.upper())
        caption.setObjectName("fieldLabel")
        field = QLineEdit()
        field.setPlaceholderText(placeholder)
        block.addWidget(caption)
        block.addWidget(field)
        return field, block

    # ------------------------------------------------------------------
    # Timers and polling
    # ------------------------------------------------------------------

    def _start_timers(self) -> None:
        self._timers = []
        for interval, slot in (
            (CLOCK_POLL_MS, self._tick_clock),
            (OUTPUT_POLL_MS, self._drain_output),
            (SAMPLE_POLL_MS, self._poll_samples),
            (ESTIMATE_POLL_MS, self._poll_estimates),
        ):
            timer = QTimer(self)
            timer.timeout.connect(slot)
            timer.start(interval)
            self._timers.append(timer)

    def _tick_clock(self) -> None:
        now = datetime.now()
        self.clock_label.setText(now.strftime("%H:%M"))
        self.date_label.setText(now.strftime("%a, %b %-d"))

    def _queue_output(self, line: str) -> None:
        """Called from the controller's reader threads."""

        self.output_queue.put(line)

    def _drain_output(self) -> None:
        while True:
            try:
                line = self.output_queue.get_nowait()
            except queue.Empty:
                break
            shown = clean_log_line(line)
            if shown is not None:
                self.log_pane.appendPlainText(shown)

            notice = parse_model_notice(line)
            if notice is not None:
                self._apply_notice(notice)

            if self.pending_sensor_port is not None and GATEWAY_READY_MARKER in line:
                self._start_pending_sensor(self.session_token)

        if (
            self.controller.gateway is not None
            and self.controller.gateway.poll() is not None
            and not self.stopping
        ):
            self.stopping = True
            self._append_log("[gui] Gateway stopped unexpectedly.")
            self.controller.stop()
            self._set_idle("Gateway stopped unexpectedly.")

    def _poll_samples(self) -> None:
        if not self.controller.is_running() or self.stopping:
            return

        samples = fetch_samples(self.last_sample_id, SAMPLE_BATCH)
        if not samples:
            return

        self.last_sample_id = samples[-1][0]
        ecg = [row[3] for row in samples]
        self.ecg_card.view.append(ecg)
        self.ecg_recent.extend(ecg)
        self._update_ecg_status()
        ppg = [row[2] for row in samples]
        self.ppg_card.view.append(ppg)
        self.ppg_history.extend(ppg)

        bpm = estimate_pulse_rate(list(self.ppg_history))
        # Without a fresh rate the last one stays rather than "--".
        if bpm is None:
            return
        self.pulse_rate = bpm
        # The waveform header follows the live trace; the BPM readout waits
        # for the next estimate so it changes together with SYS and DIA.
        self.ppg_card.rate.setText(f"{bpm:.0f} bpm")

    def _update_ecg_status(self) -> None:
        if len(self.ecg_recent) < ECG_CHECK_WINDOW:
            return
        span = max(self.ecg_recent) - min(self.ecg_recent)
        self.ecg_card.rate.setText("no signal" if span < ECG_MIN_SPAN_V else "")

    def _poll_estimates(self) -> None:
        if not self.controller.is_running() or self.stopping:
            return

        fresh = fetch_estimates(self.last_estimate_id)
        if not fresh:
            return

        self.last_estimate_id = fresh[-1].row_id
        self.estimates.extend(fresh)
        if self.pulse_rate is not None:
            for estimate in fresh:
                self.estimate_bpm[estimate.row_id] = self.pulse_rate

        # A new number means the model is answering again, whatever it last
        # complained about.
        if self.model_notice is not None and self.model_notice.blocking:
            self.model_notice = None

        self._refresh_estimate_views()

    def _apply_notice(self, notice: ModelNotice) -> None:
        """Show what the model service is doing instead of answering.

        While it refuses windows no row reaches bp_estimate, so without this
        the last reading would stay on screen looking current.
        """

        self.model_notice = notice

        if notice.kind == "calibrating":
            # Expected at the start of every calibrated session; not an alarm.
            self._clear_latest_reading(notice.message, "Calibrating")
        elif notice.blocking:
            self._clear_latest_reading(notice.message, "See the warning above")
            self.warning_banner.setText(notice.message)
            self.warning_banner.setVisible(True)
        elif notice.kind == "calibrated":
            self.status_line.setText("Anchor set; the next window gives the first estimate.")
        elif notice.kind == "recovered":
            self.warning_banner.setVisible(False)
            self._apply_category(None)
            self.status_line.setText("PPG recovered; waiting for the next estimate.")
        elif self.estimates:
            self._apply_warnings(self.estimates[-1])
        else:
            self.warning_banner.setVisible(False)

    def _clear_latest_reading(self, reason: str, category_text: str) -> None:
        """The newest window gave no number.

        The last accepted reading stays on screen; the status line and the
        header carry its time and say it is not current."""

        if self.estimates:
            latest = self.estimates[-1]
            self.gauge.set_reading(latest.sbp, latest.dbp)
            self.last_reading_label.setText(f"{latest.timestamp} — not current")
            reason = f"{reason} · showing last valid reading from {latest.timestamp}"
        else:
            self.gauge.set_reading(None, None)
        self._apply_category(None, category_text)
        self.status_line.setText(reason)

    def _refresh_estimate_views(self) -> None:
        if not self.estimates:
            return

        latest = self.estimates[-1]

        self.gauge.set_reading(latest.sbp, latest.dbp)
        self.sys_value.setText(f"{latest.sbp:.0f}")
        self.dia_value.setText(f"{latest.dbp:.0f}")
        # No believable rate yet: the readout keeps what it shows.
        if latest.row_id in self.estimate_bpm:
            self.bpm_value.setText(f"{self.estimate_bpm[latest.row_id]:.0f}")

        mode = "calibrated" if latest.calibrated else "population"
        self.status_line.setText(f"{mode} · {latest.timestamp}")
        self.last_reading_label.setText(f"{latest.timestamp} — last estimate")

        window = self.estimates[-AVERAGE_WINDOW:]
        self.avg_sys.set_value(sum(e.sbp for e in window) / len(window))
        self.avg_dia.set_value(sum(e.dbp for e in window) / len(window))
        rates = [self.estimate_bpm[e.row_id] for e in window if e.row_id in self.estimate_bpm]
        if rates:
            self.avg_bpm.set_value(sum(rates) / len(rates))

        self.trend.set_estimates(self.estimates)
        self._apply_category(latest)
        self._apply_warnings(latest)
        self._rebuild_history()

    def _apply_category(
        self, estimate: Estimate | None, waiting: str = "Awaiting estimate"
    ) -> None:
        if estimate is None:
            label, color, description = "No reading", "#4a6080", waiting
        else:
            category = classify(estimate.sbp, estimate.dbp)
            label, color, description = category.label, category.color, category.description
            if not estimate.trustworthy:
                # The category is a property of the number; if the number is
                # not trustworthy, neither is the label.
                description = "Unreliable — see warning"

        self.category_card.setStyleSheet(
            f"QFrame {{ background: {theme.tint(color, 0.12)};"
            f" border: 1px solid {theme.tint(color, 0.35)}; border-radius: 8px; }}"
        )
        self.category_label.setText(label)
        self.category_label.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 12px;"
            f" font-weight: 500; color: {color}; background: transparent; border: none;"
        )
        self.category_detail.setText(description)
        self.category_detail.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 10px;"
            f" color: {theme.muted(0.4)}; background: transparent; border: none;"
        )

    def _apply_warnings(self, estimate: Estimate) -> None:
        warnings = estimate.warnings()

        if warnings:
            self.warning_banner.setText("  ".join(warnings))
            self.warning_banner.setVisible(True)
        else:
            self.warning_banner.setVisible(False)

    def _rebuild_history(self) -> None:
        while self.history_layout.count() > 1:
            item = self.history_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        self.history_count.setText(f"{len(self.estimates)} ESTIMATES")

        if not self.estimates:
            self.history_layout.insertWidget(0, self.history_empty)
            return

        for index, estimate in enumerate(reversed(self.estimates)):
            self.history_layout.insertWidget(index, self._history_row(estimate))

    def _history_row(self, estimate: Estimate) -> QWidget:
        row = QFrame()
        row.setObjectName("card")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(20)

        time_label = QLabel(estimate.timestamp)
        time_label.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 11px; color: {theme.muted(0.4)};"
        )

        value = QLabel(f"{estimate.sbp:.0f}")
        value.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 21px;"
            f" font-weight: 500; color: {theme.CRIMSON};"
        )
        slash = QLabel("/")
        slash.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 17px; color: rgba(255,255,255,0.2);"
        )
        dia = QLabel(f"{estimate.dbp:.0f}")
        dia.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 21px;"
            f" font-weight: 500; color: {theme.BLUE_SOFT};"
        )
        unit = QLabel("mmHg")
        unit.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 11px; color: {theme.muted(0.35)};"
        )

        status = QLabel(estimate.status)
        status.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 11px;"
            f" color: {theme.muted(0.45) if estimate.trustworthy else theme.AMBER};"
        )

        category = classify(estimate.sbp, estimate.dbp)
        badge = Badge(
            category.label if estimate.trustworthy else "Unreliable",
            category.color if estimate.trustworthy else theme.AMBER,
        )

        layout.addWidget(time_label)
        layout.addWidget(value)
        layout.addWidget(slash)
        layout.addWidget(dia)
        layout.addWidget(unit)
        layout.addSpacing(8)
        layout.addWidget(status)
        layout.addStretch(1)
        layout.addWidget(badge)

        return row

    # ------------------------------------------------------------------
    # Model interpreter
    # ------------------------------------------------------------------

    def _detect_model_python(self) -> None:
        interpreter = find_model_python()
        self.controller.model_python = interpreter
        self.model_python_checked = True

        if interpreter is None:
            self._queue_output(
                "[gui] No interpreter with numpy+scipy+onnxruntime found. "
                "Acquisition works, but no SBP/DBP will be produced. "
                "Fix with: pip install numpy scipy onnxruntime"
            )
        else:
            self._queue_output(f"[gui] Model interpreter: {interpreter}")

    # ------------------------------------------------------------------
    # Acquisition
    # ------------------------------------------------------------------

    def _show_page(self, index: int) -> None:
        for position, button in enumerate(self.nav_buttons):
            button.setChecked(position == index)
        self.pages.setCurrentIndex(index)
        self.page_title.setText(
            ("PATIENT OVERVIEW", "READING HISTORY", "NEW SESSION")[index]
        )

    def _append_log(self, message: str) -> None:
        self.log_pane.appendPlainText(message)

    def start_acquisition(self) -> None:
        if self.controller.is_running():
            return

        try:
            port = parse_port(self.port_input.text())
            calibration = parse_calibration(self.calib_sbp.text(), self.calib_dbp.text())
        except ValueError as exc:
            self.form_error.setText(str(exc))
            self._show_page(2)
            return

        self.form_error.setText("")
        self.active_calibration = calibration
        self.session_started_at = datetime.now().isoformat(timespec="seconds")
        self.session_snapshot = existing_session_databases()
        self.session_start_sample_id = current_session_max_sample_id()
        self.last_sample_id = self.session_start_sample_id
        self.last_estimate_id = latest_bp_estimate_id()
        self.estimates.clear()
        self.pulse_rate = None
        self.estimate_bpm.clear()
        self.model_notice = None
        self.stopping = False

        self.ecg_card.view.clear()
        self.ecg_card.rate.setText("--")
        self.ecg_recent.clear()
        self.ppg_card.view.clear()
        self.ppg_history.clear()
        self.trend.set_estimates([])
        self.gauge.set_reading(None, None)
        self.warning_banner.setVisible(False)
        self._apply_category(None)
        for label in (self.sys_value, self.dia_value, self.bpm_value):
            label.setText("--")

        try:
            self.controller.start_gateway(
                port, calibration, device_offset=self.offset_check.isChecked()
            )
        except (OSError, FileNotFoundError) as exc:
            self.form_error.setText(str(exc))
            return

        self._append_log(f"[gui] Gateway started on port {port}.")
        if calibration is None:
            self._append_log(
                "[gui] No cuff reference: estimates will use the training-population "
                "mean and be tagged 'population'."
            )
        else:
            self._append_log(
                f"[gui] Cuff reference: SBP {calibration[0]:.0f} / DBP {calibration[1]:.0f} mmHg."
            )
        self._append_log(
            "[gui] Device offset: "
            + ("ON (see the model's startup line for the values)."
               if self.offset_check.isChecked() else "OFF.")
        )

        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.discard_button.setEnabled(True)
        self._set_form_enabled(False)
        self.live_badge.apply("Live", theme.EMERALD)
        self.monitor_dot.set_color(theme.EMERALD)
        self.monitor_text.setText("Monitoring")
        self.status_line.setText(
            "Waiting for the first 10 s PPG window..."
            if calibration is None
            else "Calibrating: waiting for a clean 10 s PPG window..."
        )
        self._show_page(0)

        # Start the sensor as soon as the gateway prints "listening" (seen in
        # _drain_output) instead of after a fixed 2 s: every second before the
        # first sample is a second added to the wait for the first reading.
        # The fallback covers a gateway whose banner never arrives.
        self.session_token += 1
        token = self.session_token
        self.pending_sensor_port = port
        QTimer.singleShot(
            SENSOR_START_FALLBACK_MS,
            lambda: self._start_pending_sensor(token),
        )

    def _start_pending_sensor(self, token: int) -> None:
        if token != self.session_token or self.pending_sensor_port is None:
            return
        port = self.pending_sensor_port
        self.pending_sensor_port = None
        self._start_sensor(port)

    def _start_sensor(self, port: int) -> None:
        if not self.controller.is_running() or self.controller.sensor is not None:
            return

        try:
            self.controller.start_sensor(
                self.host_input.text().strip() or "127.0.0.1",
                port,
                self.simulate_check.isChecked(),
            )
        except (OSError, FileNotFoundError) as exc:
            self._append_log(f"[gui] Could not start the sensor client: {exc}")
            return

        kind = "Simulated" if self.simulate_check.isChecked() else "Hardware"
        self._append_log(f"[gui] {kind} sensor client started.")

    def stop_and_export(self) -> None:
        if not self.controller.is_running():
            return

        suggested = default_export_path()
        suggested.parent.mkdir(parents=True, exist_ok=True)

        destination, _filter = QFileDialog.getSaveFileName(
            self,
            "Export acquired signal",
            str(suggested),
            "CSV files (*.csv);;All files (*)",
        )

        if not destination:
            self._append_log("[gui] Export cancelled; acquisition is still running.")
            return

        self.stopping = True
        self.stop_button.setEnabled(False)
        self.discard_button.setEnabled(False)
        self._append_log("[gui] Stopping acquisition and exporting...")
        QApplication.processEvents()

        self.controller.stop()

        source = newest_session_database(self.session_snapshot)
        if source is None:
            QMessageBox.critical(
                self, "Export failed", "No exported session database was created."
            )
            self._set_idle("Export failed.")
            return

        try:
            # How the session was run goes into the session database itself,
            # so the file holds the signals, the estimates and the cuff
            # reference they are relative to.
            save_session_metadata(
                source, self.active_calibration, self.session_started_at
            )
            result = export_signal_csv(
                source,
                Path(destination),
                minimum_sample_id=self.session_start_sample_id,
            )
            estimate_path = Path(destination).with_name(
                Path(destination).stem + "_bp.csv"
            )
            estimate_rows = export_estimates_csv(source, estimate_path)
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
            self._set_idle("Export failed.")
            return

        counts = session_summary(source)

        self._append_log(f"[gui] Session database: {source}")
        self._append_log(
            f"[gui]   sensor_data {counts['sensor_data']} rows, "
            f"bp_estimate {counts['bp_estimate']} rows, "
            f"session_info {counts['session_info']} rows"
        )
        self._append_log(f"[gui] Signal CSV: {result.path} ({result.row_count} rows)")
        self._append_log(f"[gui] Estimate CSV: {estimate_path} ({estimate_rows} rows)")
        self._set_idle("Export complete.")

        QMessageBox.information(
            self,
            "Export complete",
            f"Session database\n{source}\n"
            f"  sensor_data: {counts['sensor_data']} rows\n"
            f"  bp_estimate: {counts['bp_estimate']} rows\n"
            f"  session_info: {counts['session_info']} row\n\n"
            f"Signal CSV ({result.row_count} rows)\n{result.path}\n\n"
            f"Estimate CSV ({estimate_rows} rows)\n{estimate_path}",
        )

    def stop_and_discard(self) -> None:
        if not self.controller.is_running():
            return

        answer = QMessageBox.question(
            self,
            "Discard session",
            "Stop acquisition and delete everything recorded in this session?\n"
            "Signals and estimates cannot be recovered.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            self._append_log("[gui] Discard cancelled; acquisition is still running.")
            return

        if self._discard_running_session():
            self._set_idle("Session discarded, nothing saved.")

    def quit_without_saving(self) -> None:
        running = self.controller.is_running()
        answer = QMessageBox.question(
            self,
            "Quit",
            "Stop acquisition, delete this session and close the program?\n"
            "Nothing recorded in this session will be kept."
            if running
            else "Close the program?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return

        if running and not self._discard_running_session():
            return

        self.close()

    def _discard_running_session(self) -> bool:
        """Stops the gateway and sensor and deletes the session's files.

        Returns False, after telling the operator, if some files could not
        be deleted."""
        self.stopping = True
        self.stop_button.setEnabled(False)
        self.discard_button.setEnabled(False)
        self._append_log("[gui] Stopping acquisition and discarding the session...")
        QApplication.processEvents()

        self.controller.stop()

        try:
            removed = discard_session_files(self.session_snapshot)
        except OSError as exc:
            QMessageBox.critical(self, "Discard failed", str(exc))
            self._set_idle("Discard failed; some session files may remain.")
            return False

        for path in removed:
            self._append_log(f"[gui] Deleted {path}")
        return True

    def _set_idle(self, message: str) -> None:
        self.stopping = False
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.discard_button.setEnabled(False)
        self._set_form_enabled(True)
        self.live_badge.apply("Idle", "#4a6080")
        self.monitor_dot.set_color("#4a6080")
        self.monitor_text.setText("Idle")
        self._append_log(f"[gui] {message}")

    def _set_form_enabled(self, enabled: bool) -> None:
        for widget in (
            self.calib_sbp,
            self.calib_dbp,
            self.port_input,
            self.host_input,
            self.simulate_check,
            self.offset_check,
        ):
            widget.setEnabled(enabled)

    def closeEvent(self, event) -> None:
        if self.controller.is_running():
            answer = QMessageBox.question(
                self,
                "Acquisition running",
                "Acquisition is still running. Stop without exporting and close?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                event.ignore()
                return

            self.stopping = True
            self.controller.stop()

        event.accept()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)

    calibration = None
    if "--calib" in argv:
        index = argv.index("--calib")
        if index + 1 < len(argv):
            spec = argv[index + 1]
            if "/" in spec:
                try:
                    calibration = parse_calibration(*spec.split("/", 1))
                except ValueError:
                    calibration = None

    application = QApplication(argv)
    application.setApplicationName("BP Monitor")

    sans, mono = theme.load_fonts()
    theme.FONT_SANS = sans
    theme.FONT_MONO = mono
    application.setFont(QFont(sans, 10))
    application.setStyleSheet(theme.stylesheet(sans, mono))

    window = MainWindow(calibration)
    if "--fullscreen" in argv:
        window.showFullScreen()
    else:
        window.show()

    # Kiosk boot: start recording without a click, once the event loop runs
    # so the window is already on screen when the gateway comes up.
    if "--autostart" in argv:
        QTimer.singleShot(0, window.start_acquisition)

    return application.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
