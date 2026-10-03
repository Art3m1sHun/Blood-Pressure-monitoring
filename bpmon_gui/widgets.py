"""Custom-painted widgets: the gauge, the waveforms and the trend chart.

The SVG and canvas drawing in design/figma_App.tsx is reproduced with
QPainter. Geometry constants are the design's own, scaled to the widget.
"""

from __future__ import annotations

import math

from PyQt5.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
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

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        # A faint top hairline, as if light were catching the panel's edge --
        # cheap since Card only repaints on resize/content change, never on a
        # timer.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 13), 1))
        painter.drawLine(QPointF(12, 0.5), QPointF(self.width() - 12, 0.5))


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
        self._color = None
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
        same_color = color == self._color
        self._color = color
        self.label.setText(text)
        self.dot.set_color(color)
        if same_color:
            # Polling calls this ~1/s even when nothing changed; skip
            # recomputing the stylesheet string when only the text moved.
            return
        family = theme.FONT_MONO if self._mono else theme.FONT_SANS
        self.setStyleSheet(
            f"QFrame {{ background: {theme.tint(color, 0.1)};"
            f" border: 1px solid {theme.tint(color, 0.25)};"
            f" border-radius: 11px; }}"
            f" QLabel {{ color: {color}; font-family: '{family}'; font-size: 11px; }}"
        )


class StatPill(QFrame):
    """Label above a large mono number with its unit."""

    def __init__(self, label: str, unit: str, color: str) -> None:
        super().__init__()
        self.setObjectName("pill")
        self._color = color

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
        row.addStretch(1)

        layout.addWidget(caption)
        layout.addLayout(row)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        # A left-edge accent bar so SYS/DIA/Pulse pills are distinguishable
        # by color at a glance, not just by reading the caption.
        accent = QColor(self._color)
        accent.setAlpha(140)
        painter.fillRect(QRectF(0, 6, 3, self.height() - 12), accent)
        painter.setPen(QPen(QColor(255, 255, 255, 13), 1))
        painter.drawLine(QPointF(10, 0.5), QPointF(self.width() - 10, 0.5))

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

        # The needle eases to a new fraction instead of jumping there. This
        # is safe to animate: set_reading() only ever fires from the ~1s
        # estimate poll, never from the 250ms sample poll.
        self._display_fraction = 0.0
        self._fraction_animation = QVariantAnimation(self)
        self._fraction_animation.setDuration(450)
        self._fraction_animation.setEasingCurve(QEasingCurve.OutCubic)
        self._fraction_animation.valueChanged.connect(self._on_fraction_step)

    def _on_fraction_step(self, value) -> None:
        self._display_fraction = float(value)
        self.update()

    def set_reading(self, systolic: float | None, diastolic: float | None) -> None:
        self._systolic = systolic
        self._diastolic = diastolic

        if systolic is not None:
            clamped = min(max(systolic, self.MIN_SYS), self.MAX_SYS)
            target = (clamped - self.MIN_SYS) / (self.MAX_SYS - self.MIN_SYS)
        else:
            target = 0.0

        self._fraction_animation.stop()
        self._fraction_animation.setStartValue(self._display_fraction)
        self._fraction_animation.setEndValue(target)
        self._fraction_animation.start()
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

        # Tick marks + labels at the scale ends and the two band boundaries,
        # so the color bands read as "120" / "130" without a separate legend.
        # Same angle formula as the needle below (SVG-space, un-negated).
        tick_pen = QPen(QColor(255, 255, 255, 70), max(1.1 * scale, 1.0))
        painter.setFont(QFont(theme.FONT_MONO, max(int(6 * scale), 5)))
        for tick_frac, label in ((0.0, None), (30 / 90, "120"), (40 / 90, "130"), (1.0, None)):
            angle = math.radians(self.START_ANGLE + tick_frac * self.SWEEP)
            inner = radius - width * 0.7
            outer = radius + width * 0.5
            painter.setPen(tick_pen)
            painter.drawLine(
                QPointF(cx + inner * math.cos(angle), cy + inner * math.sin(angle)),
                QPointF(cx + outer * math.cos(angle), cy + outer * math.sin(angle)),
            )
            if label is not None:
                label_radius = outer + 8.0 * scale
                lx = cx + label_radius * math.cos(angle)
                ly = cy + label_radius * math.sin(angle)
                painter.setPen(QColor(255, 255, 255, 90))
                painter.drawText(
                    QRectF(lx - 14 * scale, ly - 7 * scale, 28 * scale, 14 * scale),
                    Qt.AlignCenter,
                    label,
                )

        systolic = self._systolic
        diastolic = self._diastolic
        has_reading = systolic is not None and diastolic is not None

        if has_reading:
            category = classify(systolic, diastolic)
            accent = QColor(category.color)
        else:
            accent = QColor("#b0c4d8")
            accent.setAlpha(70)

        fraction = self._display_fraction

        if has_reading:
            arc(0.0, fraction, accent)

            angle = math.radians(self.START_ANGLE + fraction * self.SWEEP)
            needle_radius = radius - width * 0.85
            needle_point = QPointF(cx + needle_radius * math.cos(angle),
                                    cy + needle_radius * math.sin(angle))

            # Cheap glow: a larger, low-alpha dot underneath the solid one,
            # same halo-under-stroke trick WaveformView uses for its line.
            glow = QColor(accent)
            glow.setAlpha(40)
            painter.setPen(Qt.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(needle_point, 8.0 * scale, 8.0 * scale)

            painter.setBrush(accent)
            painter.drawEllipse(needle_point, 5.0 * scale, 5.0 * scale)

            hub = QColor(accent)
            hub.setAlpha(100)
            painter.setBrush(hub)
            painter.drawEllipse(QPointF(cx, cy), 3.0 * scale, 3.0 * scale)

            # A thin ring around the hub for a "jeweled center" look.
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 60), 1.0))
            painter.drawEllipse(QPointF(cx, cy), 5.5 * scale, 5.5 * scale)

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
            placeholder_size = max(int(min(width, height) * 0.045), 8)
            painter.setFont(QFont(theme.FONT_MONO, placeholder_size))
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

        width = self.width()
        height = self.height()

        # Same faint grid WaveformView uses, so the trend card doesn't read
        # as sparser than the waveform cards sitting right above it.
        grid = QPen(QColor(255, 255, 255, 10), 1)
        painter.setPen(grid)
        for x in range(0, width, 40):
            painter.drawLine(x, 0, x, height)
        for y in range(0, height, 20):
            painter.drawLine(0, y, width, y)

        if len(self._estimates) < 2:
            painter.setPen(QColor(176, 196, 216, 90))
            placeholder_size = max(int(min(width, height) * 0.1), 8)
            painter.setFont(QFont(theme.FONT_MONO, placeholder_size))
            painter.drawText(
                self.rect(),
                Qt.AlignCenter,
                "two estimates needed for a trend",
            )
            return

        pad = 12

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
        # be read as a real change in the patient. Radius scales with the
        # widget so points still read at 1920x1009, not just at 1180x760.
        dot_radius = max(min(width, height) * 0.02, 2.0)
        for index, estimate in enumerate(self._estimates):
            point = QPointF(x_at(index), y_at(estimate.sbp))
            if estimate.trustworthy:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.CRIMSON))
                painter.drawEllipse(point, dot_radius, dot_radius)
            else:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(theme.AMBER), 1.4))
                painter.drawEllipse(point, dot_radius * 1.5, dot_radius * 1.5)
