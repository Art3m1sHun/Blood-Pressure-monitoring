"""Main window for the PyQt5 blood-pressure GUI.

Follows the layout of design/figma_App.tsx: a 180 px sidebar, a top bar, and
three pages (Dashboard, History, Record). The mockup's fake readings and
animated waveforms are replaced by the real pipeline — bin/gateway writes
current_session.db, and this reads sensor_data and bp_estimate from it.
"""

from __future__ import annotations

import os
import queue
import signal
import sqlite3
import sys
import threading
from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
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
    ECG_BAND,
    Estimate,
    GUI_PID_FILE,
    MODEL_DIRS,
    PatientInfo,
    PPG_BAND,
    SAMPLE_RATE_HZ,
    WindowQuality,
    classify,
    current_session_max_sample_id,
    default_export_path,
    estimate_heart_rate,
    existing_session_databases,
    export_estimates_csv,
    export_quality_csv,
    export_signal_csv,
    fetch_estimates,
    fetch_samples,
    fetch_window_quality,
    find_model_python,
    latest_bp_estimate_id,
    latest_window_quality_id,
    newest_session_database,
    parse_calibration,
    parse_patient_info,
    parse_port,
    save_session_metadata,
    rejection_rate,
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
ESTIMATE_POLL_MS = 1000
OUTPUT_POLL_MS = 200
CLOCK_POLL_MS = 1000
SAMPLE_BATCH = 300
WAVEFORM_CAPACITY = 500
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


class MainWindow(QMainWindow):
    def __init__(
        self,
        calibration: tuple[float, float] | None = None,
        patient: PatientInfo | None = None,
    ) -> None:
        super().__init__()

        self.setWindowTitle("BP Monitor")
        self.resize(1180, 760)
        self.setMinimumSize(1000, 680)

        self.controller = AcquisitionController(self._queue_output)
        self.output_queue: queue.Queue[str] = queue.Queue()
        self.estimates: list[Estimate] = []
        self.windows: list[WindowQuality] = []
        self.active_calibration: tuple[float, float] | None = None
        self.active_patient: PatientInfo | None = None
        self.session_started_at = ""
        self.session_snapshot: set[Path] = set()
        self.session_start_sample_id = 0
        self.last_sample_id = 0
        self.last_estimate_id = 0
        self.last_quality_id = 0
        self.model_python_checked = False
        self.stopping = False
        self._stop_requested = False
        # Set together with _stop_requested by the SIGINT handler (main()) so
        # _drain_output knows to close the window afterward -- SIGUSR1 sets
        # only _stop_requested, since a remote --stop should not also close
        # the GUI the operator is watching.
        self._quit_after_stop = False

        self._build_ui()

        if calibration is not None:
            self.calib_sbp.setText(f"{calibration[0]:g}")
            self.calib_dbp.setText(f"{calibration[1]:g}")

        if patient is not None:
            if patient.age is not None:
                self.patient_age.setText(f"{patient.age:g}")
            if patient.height_cm is not None:
                self.patient_height.setText(f"{patient.height_cm:g}")
            if patient.weight_kg is not None:
                self.patient_weight.setText(f"{patient.weight_kg:g}")
            self._update_patient_summary()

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

        model_section = QVBoxLayout()
        model_section.setContentsMargins(12, 12, 12, 0)
        model_section.setSpacing(6)
        model_section.addWidget(section_label("Model"))

        model_box = QFrame()
        model_box.setObjectName("pill")
        model_layout = QVBoxLayout(model_box)
        model_layout.setContentsMargins(2, 2, 2, 2)
        model_layout.setSpacing(2)

        # Picks which model directory the gateway's inference service loads
        # on the next start (see AcquisitionController.build_environment /
        # infer_service.py's BP_MODEL_DIR) and hides/shows the ECG card to
        # match. The gateway still acquires and feeds it ECG regardless --
        # only the model input changes. "PPG" selects PPG-model (PPG plus
        # optional demographics). Locked once acquisition starts: the service loads its model
        # once at gateway startup, so switching mid-session would have no
        # effect while looking like it did.
        self.model_buttons: dict[str, QPushButton] = {}
        for mode in ("PPG", "PPG-ECG"):
            button = QPushButton(mode)
            button.setObjectName("modelButton")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked, m=mode: self._set_model_mode(m))
            model_layout.addWidget(button)
            self.model_buttons[mode] = button

        self.model_mode = "PPG-ECG"
        self.model_buttons[self.model_mode].setChecked(True)
        model_section.addWidget(model_box)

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
        self.monitor_dot.set_color(theme.SLATE_500)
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
        layout.addLayout(model_section)
        layout.addStretch(1)
        layout.addLayout(footer)

        return sidebar

    def _set_model_mode(self, mode: str) -> None:
        self.model_mode = mode
        for name, button in self.model_buttons.items():
            button.setChecked(name == mode)
        self.ecg_card.setVisible(mode == "PPG-ECG")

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
        self.live_badge = Badge("Idle", theme.SLATE_500)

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
        layout.setContentsMargins(theme.SPACE_LG, theme.SPACE_MD, theme.SPACE_LG, theme.SPACE_LG)
        layout.setSpacing(theme.SPACE_LG - 2)
        # Wider than the 240px original: at the deployed 1920px fullscreen
        # width the right column absorbed all the extra space via
        # setColumnStretch(1, 1), leaving the gauge/averages/ranges rail
        # looking thin next to it.
        layout.setColumnMinimumWidth(0, 280)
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

        average_card = Card(padding=12)
        average_card.body.addWidget(section_label(f"Last {AVERAGE_WINDOW} estimates"))
        self.avg_sys = StatPill("Systolic", "mmHg", theme.CRIMSON)
        self.avg_dia = StatPill("Diastolic", "mmHg", theme.BLUE_SOFT)
        self.avg_bpm = StatPill("Pulse", "bpm", theme.EMERALD)
        for pill in (self.avg_sys, self.avg_dia, self.avg_bpm):
            average_card.body.addWidget(pill)

        ranges_card = Card(padding=12)
        ranges_card.body.addWidget(section_label("Ranges"))
        for label, span, color in CATEGORY_RANGES:
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(StatusDot(color, 6))
            name = QLabel(label)
            name.setStyleSheet(f"font-size: 12px; color: {theme.SLATE_200};")
            value = QLabel(span)
            value.setStyleSheet(
                f"font-family: '{theme.FONT_MONO}'; font-size: 10px; color: {theme.muted(0.4)};"
            )
            row.addWidget(name)
            row.addStretch(1)
            row.addWidget(value)
            ranges_card.body.addLayout(row)

        left.addWidget(gauge_card)
        left.addWidget(average_card)
        left.addWidget(ranges_card)
        left.addStretch(1)

        right = QVBoxLayout()
        right.setSpacing(theme.SPACE_LG)

        self.ecg_card = WaveformCard("ECG — Lead II", theme.EMERALD, ECG_BAND)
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

        right.addWidget(self.ecg_card, 1)
        right.addWidget(self.ppg_card, 1)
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
        left_scroll.setFixedWidth(280)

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
        layout.setContentsMargins(theme.SPACE_LG, theme.SPACE_MD, theme.SPACE_LG, theme.SPACE_LG)
        layout.setSpacing(theme.SPACE_SM + 2)

        history_header = QHBoxLayout()
        self.history_count = QLabel("0 ESTIMATES")
        self.history_count.setObjectName("sectionLabel")
        history_header.addWidget(self.history_count)
        history_header.addStretch(1)
        self.patient_summary_label = QLabel("")
        self.patient_summary_label.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 11px; color: {theme.muted(0.35)};"
        )
        history_header.addWidget(self.patient_summary_label)
        layout.addLayout(history_header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        self.history_layout = QVBoxLayout(holder)
        self.history_layout.setContentsMargins(0, 0, 8, 0)
        self.history_layout.setSpacing(8)
        self.history_layout.addStretch(1)
        scroll.setWidget(holder)

        self.history_empty = QLabel(
            "No estimates yet. Start acquisition from the Record page; the first "
            "one arrives after a 10 s window has been collected."
        )
        self.history_empty.setWordWrap(True)
        self.history_empty.setStyleSheet(f"color: {theme.muted(0.4)}; font-size: 12px;")
        self.history_layout.insertWidget(0, self.history_empty)

        layout.addWidget(scroll, 1)
        return page

    def _build_record(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(theme.SPACE_LG, theme.SPACE_MD, theme.SPACE_LG, theme.SPACE_LG)
        outer.setSpacing(theme.SPACE_MD)

        columns = QHBoxLayout()
        columns.setSpacing(theme.SPACE_MD + 2)

        form_card = Card(padding=18)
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
            "The model predicts a change against one real cuff measurement. "
            "Leave both blank to fall back to the training-population mean, "
            "which roughly doubles the error."
        )
        calib_hint.setWordWrap(True)
        calib_hint.setStyleSheet(f"font-size: 11px; color: {theme.muted(0.4)};")
        form_card.body.addWidget(calib_hint)

        form_card.body.addSpacing(6)
        form_card.body.addWidget(section_label("Patient"))

        # Not fed to the model -- it takes none. Snapshotted into
        # self.active_patient when acquisition starts and written to the
        # exported session's session_info table alongside the calibration
        # point (see start_acquisition / stop_and_export), plus shown live
        # on the History page.
        patient_row = QHBoxLayout()
        patient_row.setSpacing(10)
        self.patient_age, age_block = self._inline_field("Age", "45")
        self.patient_height, height_block = self._inline_field("Height (cm)", "175")
        self.patient_weight, weight_block = self._inline_field("Weight (kg)", "78")
        patient_row.addLayout(age_block)
        patient_row.addLayout(height_block)
        patient_row.addLayout(weight_block)
        form_card.body.addLayout(patient_row)

        bmi_row = QHBoxLayout()
        bmi_row.setSpacing(10)
        bmi_block = QVBoxLayout()
        bmi_block.setSpacing(5)
        bmi_caption = QLabel("BMI")
        bmi_caption.setObjectName("fieldLabel")
        self.patient_bmi = QLabel("—")
        self.patient_bmi.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 13px; color: {theme.muted(0.5)};"
            f" padding: 8px 10px; background: {theme.SURFACE_STRONG}; border-radius: 8px;"
        )
        bmi_block.addWidget(bmi_caption)
        bmi_block.addWidget(self.patient_bmi)

        sex_block = QVBoxLayout()
        sex_block.setSpacing(5)
        sex_caption = QLabel("GENDER")
        sex_caption.setObjectName("fieldLabel")
        self.patient_sex = QComboBox()
        self.patient_sex.addItems(["—", "Male", "Female", "Other"])
        sex_block.addWidget(sex_caption)
        sex_block.addWidget(self.patient_sex)

        bmi_row.addLayout(bmi_block)
        bmi_row.addLayout(sex_block)
        form_card.body.addLayout(bmi_row)

        for field in (self.patient_age, self.patient_height, self.patient_weight):
            field.textChanged.connect(self._update_patient_summary)
        self.patient_sex.currentTextChanged.connect(self._update_patient_summary)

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

        buttons.addWidget(self.start_button, 1)
        buttons.addWidget(self.stop_button, 1)
        form_card.body.addLayout(buttons)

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

    def _current_patient_info(self) -> PatientInfo:
        return parse_patient_info(
            self.patient_age.text(),
            self.patient_height.text(),
            self.patient_weight.text(),
            self.patient_sex.currentText(),
        )

    def _update_patient_summary(self) -> None:
        age = self.patient_age.text().strip()
        height = self.patient_height.text().strip()
        weight = self.patient_weight.text().strip()
        sex = self.patient_sex.currentText()
        bmi_value = self._current_patient_info().bmi

        color = theme.muted(0.5)
        if bmi_value is not None:
            color = theme.AMBER if (bmi_value < 18.5 or bmi_value >= 30) else theme.EMERALD
        self.patient_bmi.setText("—" if bmi_value is None else f"{bmi_value:.1f}")
        self.patient_bmi.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 13px; color: {color};"
            f" padding: 8px 10px; background: {theme.SURFACE_STRONG}; border-radius: 8px;"
        )

        tags = []
        if age:
            tags.append(f"{age} yrs")
        if sex != "—":
            tags.append(sex)
        if height:
            tags.append(f"{height} cm")
        if weight:
            tags.append(f"{weight} kg")
        if bmi_value is not None:
            tags.append(f"BMI {bmi_value:.1f}")
        self.patient_summary_label.setText("  ·  ".join(tags))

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
        # Set by the SIGUSR1 handler registered in main(). The handler itself
        # only flips this flag -- a signal handler can fire between any two
        # bytecodes, so it must not touch Qt widgets directly. Polled here
        # (every OUTPUT_POLL_MS) rather than from the handler.
        if self._stop_requested:
            self._stop_requested = False
            self.stop_and_export_headless()
            if self._quit_after_stop:
                QApplication.instance().quit()

        while True:
            try:
                line = self.output_queue.get_nowait()
            except queue.Empty:
                break
            self.log_pane.appendPlainText(line)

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
        self.ecg_card.view.append([row[2] for row in samples])
        self.ppg_card.view.append([row[3] for row in samples])

        bpm = estimate_heart_rate(self.ecg_card.view.values())
        text = "--" if bpm is None else f"{bpm:.0f}"
        self.bpm_value.setText(text)
        self.ecg_card.rate.setText("-- bpm" if bpm is None else f"{bpm:.0f} bpm")
        self.ppg_card.rate.setText(f"{len(samples)} new")
        self.avg_bpm.set_value(bpm)

    def _poll_estimates(self) -> None:
        if not self.controller.is_running() or self.stopping:
            return

        fresh = fetch_estimates(self.last_estimate_id)
        fresh_windows = fetch_window_quality(self.last_quality_id)
        if not fresh and not fresh_windows:
            return

        if fresh:
            self.last_estimate_id = fresh[-1].row_id
            self.estimates.extend(fresh)
        if fresh_windows:
            self.last_quality_id = fresh_windows[-1].row_id
            self.windows.extend(fresh_windows)
        self._refresh_estimate_views()

    def _refresh_estimate_views(self) -> None:
        latest_window = self.windows[-1] if self.windows else None

        if latest_window is not None and not latest_window.accepted:
            self._show_rejected_window(latest_window)
            return

        if not self.estimates:
            return

        latest = self.estimates[-1]

        self.gauge.set_reading(latest.sbp, latest.dbp)
        self.sys_value.setText(f"{latest.sbp:.0f}")
        self.dia_value.setText(f"{latest.dbp:.0f}")

        mode = "calibrated" if latest.calibrated else "population"
        sqi = "" if latest.sqi is None else f" · SQI {latest.sqi:.2f}"
        self.status_line.setText(f"{mode} · {latest.timestamp}{sqi}{self._rejection_summary()}")
        self.last_reading_label.setText(f"{latest.timestamp} — last estimate")

        window = self.estimates[-AVERAGE_WINDOW:]
        self.avg_sys.set_value(sum(e.sbp for e in window) / len(window))
        self.avg_dia.set_value(sum(e.dbp for e in window) / len(window))

        self.trend.set_estimates(self.estimates)
        self._apply_category(latest)
        self._apply_warnings(latest)
        self._rebuild_history()

    def _rejection_summary(self) -> str:
        rejected, total = rejection_rate(self.windows)
        return f" · {rejected}/{total} windows rejected" if total else ""

    def _show_rejected_window(self, window: WindowQuality) -> None:
        """The newest window failed the signal quality index, so the model
        never ran on it. Blank the readout rather than leave the previous
        number standing: it is no longer the current reading, and showing it
        as one is the failure this codebase keeps hitting. The trend,
        averages and history keep the accepted estimates, which are still
        valid for the moments they were taken."""

        self.gauge.set_reading(None, None)
        self.sys_value.setText("--")
        self.dia_value.setText("--")

        sqi = "?" if window.sqi is None else f"{window.sqi:.2f}"
        self.status_line.setText(
            f"no estimate · {window.timestamp} · SQI {sqi}{self._rejection_summary()}"
        )
        if self.estimates:
            self.last_reading_label.setText(
                f"{self.estimates[-1].timestamp} — last estimate (not current)"
            )

        self._apply_category(None, rejected=True)
        self.warning_banner.setText(window.rejection_notice())
        self.warning_banner.setVisible(True)

    def _apply_category(self, estimate: Estimate | None, rejected: bool = False) -> None:
        if rejected:
            label, color, description = "No reading", theme.AMBER, "Signal rejected — see warning"
        elif estimate is None:
            label, color, description = "No reading", theme.SLATE_500, "Awaiting estimate"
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
        layout.setContentsMargins(theme.SPACE_LG + 4, theme.SPACE_MD, theme.SPACE_LG + 4, theme.SPACE_MD)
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
        self.active_patient = self._current_patient_info()
        self.session_started_at = datetime.now().isoformat(timespec="seconds")
        self.session_snapshot = existing_session_databases()
        self.session_start_sample_id = current_session_max_sample_id()
        self.last_sample_id = self.session_start_sample_id
        self.last_estimate_id = latest_bp_estimate_id()
        self.last_quality_id = latest_window_quality_id()
        self.estimates.clear()
        self.windows.clear()
        self.stopping = False

        self.ecg_card.view.clear()
        self.ppg_card.view.clear()
        self.trend.set_estimates([])
        self.gauge.set_reading(None, None)
        self.warning_banner.setVisible(False)
        self._apply_category(None)
        for label in (self.sys_value, self.dia_value, self.bpm_value):
            label.setText("--")

        try:
            self.controller.start_gateway(port, calibration, self.model_mode, self.active_patient)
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

        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self._set_form_enabled(False)
        self.live_badge.apply("Live", theme.EMERALD)
        self.monitor_dot.set_color(theme.EMERALD)
        self.monitor_text.setText("Monitoring")
        self.status_line.setText("Waiting for the first 10 s window...")
        self._show_page(0)

        QTimer.singleShot(2000, lambda: self._start_sensor(port))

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

        self._perform_stop_and_export(Path(destination))

    def stop_and_export_headless(self) -> None:
        """Same as stop_and_export(), but for a remote request (SIGUSR1, via
        `./blood_pressure --stop`) rather than the Stop-and-Export button --
        there is no dialog to prompt for a destination, so it picks one the
        same way the button's dialog is pre-filled.
        """

        if not self.controller.is_running():
            self._append_log(
                "[gui] Received a stop request, but acquisition is not running."
            )
            return

        destination = default_export_path()
        destination.parent.mkdir(parents=True, exist_ok=True)
        self._append_log(f"[gui] Stop requested externally; exporting to {destination}")
        # silent=True: this runs from a signal handler's flag (SIGUSR1 or
        # SIGINT -- see main()), possibly with nobody at the keyboard to
        # dismiss a modal dialog. A SIGINT in particular must be able to
        # fully close the window afterward (see _quit_after_stop in
        # _drain_output); a blocked-on-modal exec_() would leave the process
        # hanging exactly like the bug this was meant to fix.
        self._perform_stop_and_export(destination, silent=True)

    def _perform_stop_and_export(self, destination: Path, silent: bool = False) -> None:
        self.stopping = True
        self.stop_button.setEnabled(False)
        self._append_log("[gui] Stopping acquisition and exporting...")
        QApplication.processEvents()

        self.controller.stop()

        source = newest_session_database(self.session_snapshot)
        if source is None:
            message = "No exported session database was created."
            if silent:
                self._append_log(f"[gui] Export failed: {message}")
            else:
                QMessageBox.critical(self, "Export failed", message)
            self._set_idle("Export failed.")
            return

        try:
            # How the session was run goes into the session database itself,
            # so the file holds the signals, the estimates and the cuff
            # reference they are relative to.
            save_session_metadata(
                source,
                self.active_calibration,
                self.session_started_at,
                self.active_patient,
            )
            result = export_signal_csv(
                source,
                destination,
                minimum_sample_id=self.session_start_sample_id,
            )
            estimate_path = destination.with_name(destination.stem + "_bp.csv")
            estimate_rows = export_estimates_csv(source, estimate_path)
            quality_path = destination.with_name(destination.stem + "_quality.csv")
            rejected, windows = export_quality_csv(source, quality_path)
        except (OSError, ValueError, sqlite3.Error) as exc:
            if silent:
                self._append_log(f"[gui] Export failed: {exc}")
            else:
                QMessageBox.critical(self, "Export failed", str(exc))
            self._set_idle("Export failed.")
            return

        counts = session_summary(source)

        self._append_log(f"[gui] Session database: {source}")
        self._append_log(
            f"[gui]   sensor_data {counts['sensor_data']} rows, "
            f"bp_estimate {counts['bp_estimate']} rows, "
            f"window_quality {counts['window_quality']} rows, "
            f"session_info {counts['session_info']} rows"
        )
        self._append_log(f"[gui] Signal CSV: {result.path} ({result.row_count} rows)")
        self._append_log(f"[gui] Estimate CSV: {estimate_path} ({estimate_rows} rows)")
        self._append_log(
            f"[gui] Quality CSV: {quality_path} ({rejected}/{windows} windows rejected)"
        )
        self._set_idle("Export complete.")

        if not silent:
            QMessageBox.information(
                self,
                "Export complete",
                f"Session database\n{source}\n"
                f"  sensor_data: {counts['sensor_data']} rows\n"
                f"  bp_estimate: {counts['bp_estimate']} rows\n"
                f"  session_info: {counts['session_info']} row\n\n"
                f"Signal CSV ({result.row_count} rows)\n{result.path}\n\n"
                f"Estimate CSV ({estimate_rows} rows)\n{estimate_path}\n\n"
                f"Quality CSV ({rejected}/{windows} windows rejected)\n{quality_path}",
            )

    def _set_idle(self, message: str) -> None:
        self.stopping = False
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self._set_form_enabled(True)
        self.live_badge.apply("Idle", theme.SLATE_500)
        self.monitor_dot.set_color(theme.SLATE_500)
        self.monitor_text.setText("Idle")
        self._append_log(f"[gui] {message}")

    def _set_form_enabled(self, enabled: bool) -> None:
        for widget in (
            self.calib_sbp,
            self.calib_dbp,
            self.port_input,
            self.host_input,
            self.simulate_check,
            *self.model_buttons.values(),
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


def _argv_value(argv: list[str], flag: str) -> str | None:
    if flag not in argv:
        return None
    index = argv.index(flag)
    return argv[index + 1] if index + 1 < len(argv) else None


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)

    calibration = None
    calib_spec = _argv_value(argv, "--calib")
    if calib_spec and "/" in calib_spec:
        try:
            calibration = parse_calibration(*calib_spec.split("/", 1))
        except ValueError:
            calibration = None

    # parse_patient_info() never raises -- a blank or unparsable field just
    # becomes None -- so this is safe even when none of --age/--height
    # /--weight were passed.
    patient = parse_patient_info(
        _argv_value(argv, "--age") or "",
        _argv_value(argv, "--height") or "",
        _argv_value(argv, "--weight") or "",
        "—",
    )

    model_mode = _argv_value(argv, "--model-mode")

    application = QApplication(argv)
    application.setApplicationName("BP Monitor")

    sans, mono = theme.load_fonts()
    theme.FONT_SANS = sans
    theme.FONT_MONO = mono
    application.setFont(QFont(sans, 10))
    application.setStyleSheet(theme.stylesheet(sans, mono))

    window = MainWindow(calibration, patient)
    if "--sim" in argv:
        window.simulate_check.setChecked(True)
    if model_mode in MODEL_DIRS:
        window._set_model_mode(model_mode)
    if "--fullscreen" in argv:
        window.showFullScreen()
    else:
        window.show()

    # Lets `./blood_pressure --stop` find this GUI and ask it (SIGUSR1) to
    # stop and export -- see stop_and_export_headless() and _drain_output().
    try:
        GUI_PID_FILE.write_text(str(os.getpid()))
    except OSError:
        pass

    def _cleanup_pid_file() -> None:
        try:
            GUI_PID_FILE.unlink()
        except OSError:
            pass

    application.aboutToQuit.connect(_cleanup_pid_file)

    if hasattr(signal, "SIGUSR1"):

        def _handle_stop_signal(_signum, _frame) -> None:
            # A signal handler can run between any two bytecodes, so it must
            # not touch Qt widgets itself -- just flip a flag that the
            # already-running OUTPUT_POLL_MS timer picks up (_drain_output).
            window._stop_requested = True

        signal.signal(signal.SIGUSR1, _handle_stop_signal)

    # Ctrl-C in the launching terminal only reaches this process: gateway and
    # sensor are started with start_new_session=True (AcquisitionController
    # in core.py) precisely so controller.stop() can killpg() them as a unit
    # independent of whatever else is in this terminal's job -- but that same
    # isolation means their own process group never sees this SIGINT. Left
    # unhandled here, Python's default SIGINT action raises KeyboardInterrupt
    # and kills only the GUI, orphaning gateway/sensor still bound to the
    # port. Route it through the same flag-polled-by-timer path as SIGUSR1
    # instead, so Ctrl-C actually calls controller.stop() before the window
    # closes -- fixing the exact "port stays bound after Ctrl-C" bug.
    def _handle_sigint(_signum, _frame) -> None:
        window._stop_requested = True
        window._quit_after_stop = True

    signal.signal(signal.SIGINT, _handle_sigint)

    if "--no-auto-start" not in argv:
        # start_gateway() reads controller.model_python at the moment it is
        # called, and _detect_model_python() (a background thread started in
        # MainWindow.__init__) can take longer than a fixed short delay on a
        # loaded Pi. Firing on a fixed timer risked auto-start winning that
        # race and silently launching with an interpreter that lacks
        # onnxruntime -- acquisition runs, but no SBP/DBP is ever produced
        # until the user stops and restarts by hand. Poll instead, with a
        # ceiling so a stuck detection cannot block acquisition forever.
        deadline = {"remaining_ms": 5000}

        def _auto_start_when_ready() -> None:
            if window.model_python_checked or deadline["remaining_ms"] <= 0:
                window.start_acquisition()
                return
            deadline["remaining_ms"] -= 100
            QTimer.singleShot(100, _auto_start_when_ready)

        # Still give the window a moment to finish laying out first, purely
        # cosmetic -- start_acquisition() itself is safe to call as soon as
        # the widgets exist.
        QTimer.singleShot(300, _auto_start_when_ready)

    return application.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
