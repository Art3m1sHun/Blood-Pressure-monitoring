"""Custom-painted widgets: the gauge, the waveforms and the trend chart.

The SVG and canvas drawing in design/figma_App.tsx is reproduced with
QPainter. Geometry constants are the design's own, scaled to the widget.
"""

from __future__ import annotations

import math

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import theme
from bpmon_shared.core import Estimate, classify


class Card(QFrame):
    """The rgba(255,255,255,0.03) rounded panel every section sits in."""

    def __init__(self, parent: QWidget | None = None, padding: int = 14) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(padding, padding, padding, padding)
        layout.setSpacing(10)
        self.body = layout


def section_label(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("sectionLabel")
    return label


def muted_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("mutedLabel")
    return label


class StatusDot(QWidget):
    """The small coloured dot the design puts beside every live indicator."""

    def __init__(self, color: str = theme.EMERALD, diameter: int = 6) -> None:
        super().__init__()
        self._color = QColor(color)
        self._diameter = diameter
        self.setFixedSize(diameter, diameter)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(self.rect())


class Badge(QFrame):
    """Pill with a tinted background and matching border, as in the design."""

    def __init__(self, text: str = "", color: str = theme.EMERALD, mono: bool = True) -> None:
        super().__init__()
        self._color = color
        # Scoped by object name: QLabel is itself a QFrame, so a bare "QFrame"
        # rule also drew the border around the text inside the pill.
        self.setObjectName("badge")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(6)

        self.dot = StatusDot(color, 6)
        self.label = QLabel(text)
        layout.addWidget(self.dot)
        layout.addWidget(self.label)

        self._mono = mono
        self.apply(text, color)

    def apply(self, text: str, color: str) -> None:
        self._color = color
        self.label.setText(text)
        self.dot.set_color(color)
        family = theme.FONT_MONO if self._mono else theme.FONT_SANS
        self.setStyleSheet(
            f"QFrame#badge {{ background: {theme.tint(color, 0.1)};"
            f" border: 1px solid {theme.tint(color, 0.25)};"
            f" border-radius: 11px; }}"
            f" QLabel {{ color: {color}; font-family: '{family}'; font-size: 11px; }}"
        )


class StatPill(QFrame):
    """Label above a large mono number with its unit.

    compact puts the label to the left of the number on one line, for short
    screens such as a 7-inch 1024x600 panel."""

    def __init__(self, label: str, unit: str, color: str, compact: bool = False) -> None:
        super().__init__()
        self.setObjectName("pill")
        self._color = color

        if compact:
            layout = QHBoxLayout(self)
            layout.setContentsMargins(12, 6, 12, 6)
        else:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(12, 8, 12, 9)
        layout.setSpacing(2)

        caption = QLabel(label.upper())
        caption.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 10px;"
            f" letter-spacing: 1px; color: {theme.muted(0.5)};"
        )

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        self.value = QLabel("--")
        self.value.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 19px;"
            f" font-weight: 500; color: {color};"
        )
        unit_label = QLabel(unit)
        unit_label.setStyleSheet(
            f"font-family: '{theme.FONT_MONO}'; font-size: 11px; color: {theme.muted(0.4)};"
        )

        row.addWidget(self.value)
        row.addWidget(unit_label, 0, Qt.AlignBottom)
        if not compact:
            row.addStretch(1)

        layout.addWidget(caption, 0, Qt.AlignVCenter)
        if compact:
            layout.addStretch(1)
        layout.addLayout(row)

    def set_value(self, value: float | None) -> None:
        self.value.setText("--" if value is None else f"{value:.0f}")


class GaugeDial(QWidget):
    """The 90-180 mmHg dial. Geometry from the GaugeDial component.

    SVG measures angles clockwise with y pointing down; Qt measures them
    counter-clockwise with y pointing up, so every SVG angle a is drawn at -a.
    """

    MIN_SYS = 90.0
    MAX_SYS = 180.0
    START_ANGLE = 220.0
    SWEEP = 260.0

    def __init__(self) -> None:
        super().__init__()
        # The dial's viewBox is 180x130 and the /diastolic caption sits below
        # its centre, so the widget needs the full scaled height or the text
        # collides with whatever the card puts underneath it. setFixedHeight,
        # not setMinimumHeight: with a Fixed vertical policy Qt sizes the
        # widget from its size hint and the minimum was ignored, leaving the
        # dial about 60 px short.
        self.setFixedHeight(158)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._systolic: float | None = None
        self._diastolic: float | None = None

    def set_reading(self, systolic: float | None, diastolic: float | None) -> None:
        self._systolic = systolic
        self._diastolic = diastolic
        self.update()

    def _arc_rect(self, cx: float, cy: float, radius: float) -> QRectF:
        return QRectF(cx - radius, cy - radius, radius * 2, radius * 2)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # The design's viewBox is 180x130 with the dial centred at (90, 96).
        scale = min(self.width() / 180.0, self.height() / 130.0)
        cx = self.width() / 2.0
        cy = 96.0 * scale
        radius = 72.0 * scale
        width = max(12.0 * scale, 6.0)
        rect = self._arc_rect(cx, cy, radius)

        def arc(from_frac: float, to_frac: float, color: QColor) -> None:
            start = -(self.START_ANGLE + from_frac * self.SWEEP)
            span = -((to_frac - from_frac) * self.SWEEP)
            pen = QPen(color, width)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            painter.drawArc(rect, int(start * 16), int(span * 16))

        arc(0.0, 1.0, QColor(255, 255, 255, 15))
        # Band edges at 120 and 130 mmHg over the 90-180 scale.
        arc(0.0, 30 / 90, QColor(46, 201, 158, 115))
        arc(30 / 90, 40 / 90, QColor(245, 166, 35, 115))
        arc(40 / 90, 1.0, QColor(232, 55, 90, 115))

        systolic = self._systolic
        diastolic = self._diastolic
        has_reading = systolic is not None and diastolic is not None

        if has_reading:
            category = classify(systolic, diastolic)
            accent = QColor(category.color)
            clamped = min(max(systolic, self.MIN_SYS), self.MAX_SYS)
            fraction = (clamped - self.MIN_SYS) / (self.MAX_SYS - self.MIN_SYS)
        else:
            accent = QColor("#b0c4d8")
            accent.setAlpha(70)
            fraction = 0.0

        if has_reading:
            arc(0.0, fraction, accent)

            angle = math.radians(self.START_ANGLE + fraction * self.SWEEP)
            needle_radius = radius - width * 0.85
            painter.setPen(Qt.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(
                QPointF(cx + needle_radius * math.cos(angle),
                        cy + needle_radius * math.sin(angle)),
                5.0 * scale,
                5.0 * scale,
            )

            hub = QColor(accent)
            hub.setAlpha(100)
            painter.setBrush(hub)
            painter.drawEllipse(QPointF(cx, cy), 3.0 * scale, 3.0 * scale)

        painter.setPen(QColor(255, 255, 255, 77))
        painter.setFont(QFont(theme.FONT_MONO, max(int(7 * scale), 6)))
        painter.drawText(
            QRectF(cx - 40 * scale, cy - 30 * scale, 80 * scale, 14 * scale),
            Qt.AlignCenter,
            "mmHg",
        )

        big = QFont(theme.FONT_MONO, max(int(21 * scale), 12))
        big.setWeight(QFont.Medium)
        painter.setFont(big)
        painter.setPen(QColor(255, 255, 255) if has_reading else QColor(255, 255, 255, 90))
        painter.drawText(
            QRectF(cx - 60 * scale, cy - 18 * scale, 120 * scale, 30 * scale),
            Qt.AlignCenter,
            f"{systolic:.0f}" if has_reading else "---",
        )

        painter.setFont(QFont(theme.FONT_MONO, max(int(9 * scale), 7)))
        painter.setPen(QColor(255, 255, 255, 115))
        painter.drawText(
            QRectF(cx - 60 * scale, cy + 10 * scale, 120 * scale, 18 * scale),
            Qt.AlignCenter,
            f"/{diastolic:.0f}" if has_reading else "/---",
        )


class WaveformView(QWidget):
    """Scrolling trace with the design's grid, gradient stroke and glow.

    Unlike the mockup, which animates a synthetic cycle, this plots the real
    conditioned samples the gateway has written to sensor_data.
    """

    def __init__(self, color: str, capacity: int = 500) -> None:
        super().__init__()
        self._color = QColor(color)
        self._values: list[float] = []
        self._capacity = capacity
        self.setMinimumHeight(72)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def append(self, values: list[float]) -> None:
        self._values.extend(values)
        if len(self._values) > self._capacity:
            self._values = self._values[-self._capacity:]
        self.update()

    def clear(self) -> None:
        self._values.clear()
        self.update()

    def values(self) -> list[float]:
        return list(self._values)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        width = self.width()
        height = self.height()

        grid = QPen(QColor(255, 255, 255, 10), 1)
        painter.setPen(grid)
        for x in range(0, width, 40):
            painter.drawLine(x, 0, x, height)
        for y in range(0, height, 20):
            painter.drawLine(0, y, width, y)

        if len(self._values) < 2:
            painter.setPen(QColor(176, 196, 216, 90))
            painter.setFont(QFont(theme.FONT_MONO, 9))
            painter.drawText(self.rect(), Qt.AlignCenter, "waiting for samples")
            return

        low = min(self._values)
        high = max(self._values)
        span = high - low
        if span < 1e-9:
            span = 1.0
            low -= 0.5

        middle = height * 0.55
        amplitude = height * 0.38

        path = QPainterPath()
        step = width / max(len(self._values) - 1, 1)
        for index, value in enumerate(self._values):
            normalised = (value - low) / span * 2.0 - 1.0
            point = QPointF(index * step, middle - normalised * amplitude)
            if index == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)

        gradient = QLinearGradient(0, 0, width, 0)
        faded = QColor(self._color)
        faded.setAlpha(38)
        gradient.setColorAt(0.0, faded)
        gradient.setColorAt(0.65, self._color)
        gradient.setColorAt(1.0, self._color)

        # Cheap glow: the design uses a canvas shadowBlur, which QPainter has
        # no direct equivalent for outside a graphics effect.
        halo = QColor(self._color)
        halo.setAlpha(45)
        painter.setPen(QPen(halo, 4.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)

        pen = QPen(QBrush(gradient), 1.8)
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawPath(path)


class TrendChart(QWidget):
    """Systolic and diastolic over the recent estimates, with a filled area."""

    def __init__(self, capacity: int = 14) -> None:
        super().__init__()
        self._estimates: list[Estimate] = []
        self._capacity = capacity
        self.setMinimumHeight(90)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_estimates(self, estimates: list[Estimate]) -> None:
        self._estimates = estimates[-self._capacity:]
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        if len(self._estimates) < 2:
            painter.setPen(QColor(176, 196, 216, 90))
            painter.setFont(QFont(theme.FONT_MONO, 9))
            painter.drawText(
                self.rect(),
                Qt.AlignCenter,
                "two estimates needed for a trend",
            )
            return

        pad = 12
        width = self.width()
        height = self.height()

        low = min(e.dbp for e in self._estimates) - 8
        high = max(e.sbp for e in self._estimates) + 8
        span = max(high - low, 1e-6)

        def x_at(index: int) -> float:
            return pad + index / (len(self._estimates) - 1) * (width - 2 * pad)

        def y_at(value: float) -> float:
            return height - pad - (value - low) / span * (height - 2 * pad)

        systolic = QPainterPath()
        diastolic = QPainterPath()
        for index, estimate in enumerate(self._estimates):
            sys_point = QPointF(x_at(index), y_at(estimate.sbp))
            dia_point = QPointF(x_at(index), y_at(estimate.dbp))
            if index == 0:
                systolic.moveTo(sys_point)
                diastolic.moveTo(dia_point)
            else:
                systolic.lineTo(sys_point)
                diastolic.lineTo(dia_point)

        area = QPainterPath(systolic)
        for index in reversed(range(len(self._estimates))):
            area.lineTo(QPointF(x_at(index), y_at(self._estimates[index].dbp)))
        area.closeSubpath()

        gradient = QLinearGradient(0, 0, 0, height)
        gradient.setColorAt(0.0, QColor(74, 158, 255, 31))
        gradient.setColorAt(1.0, QColor(74, 158, 255, 3))
        painter.setPen(Qt.NoPen)
        painter.setBrush(gradient)
        painter.drawPath(area)

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(theme.CRIMSON), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(systolic)

        dia_pen = QPen(QColor(theme.BLUE_SOFT), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(dia_pen)
        painter.setOpacity(0.7)
        painter.drawPath(diastolic)
        painter.setOpacity(1.0)

        # Mark low-quality or uncalibrated points so a dip in the line cannot
        # be read as a real change in the patient.
        for index, estimate in enumerate(self._estimates):
            point = QPointF(x_at(index), y_at(estimate.sbp))
            if estimate.trustworthy:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.CRIMSON))
                painter.drawEllipse(point, 2.0, 2.0)
            else:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(theme.AMBER), 1.4))
                painter.drawEllipse(point, 3.0, 3.0)
