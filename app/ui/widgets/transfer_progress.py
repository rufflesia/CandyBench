from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget


class StripedProgressBar(QProgressBar):
    def __init__(self, theme_getter: Optional[Callable[[], str]] = None, bar_height: int = 11, parent=None) -> None:
        super().__init__(parent)
        self._get_theme = theme_getter or (lambda: "dark")
        self._bar_height = bar_height
        self._stripe_offset = 0.0
        self._indeterminate_pos = 0.0

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(45)
        self._anim_timer.timeout.connect(self._tick)

        self.setTextVisible(False)
        self.setFixedHeight(bar_height)
        self.setRange(0, 100)
        self.setValue(0)

    def set_theme_getter(self, theme_getter: Callable[[], str]) -> None:
        self._get_theme = theme_getter
        self.update()

    def _is_dark(self) -> bool:
        try:
            return self._get_theme() != "light"
        except Exception:
            return True

    def _sync_timer(self) -> None:
        timer = getattr(self, "_anim_timer", None)
        if timer is None:
            return
        active = self.isVisible() and (self.maximum() == 0 or (0 < self.value() < self.maximum()))
        if active and not timer.isActive():
            timer.start()
        elif not active and timer.isActive():
            timer.stop()

    def _tick(self) -> None:
        self._stripe_offset = (self._stripe_offset + 1.2) % 20.0
        if self.maximum() == 0:
            self._indeterminate_pos = (self._indeterminate_pos + 0.025) % 1.4
        self.update()

    def setValue(self, value: int) -> None:
        super().setValue(value)
        self._sync_timer()
        self.update()

    def setRange(self, minimum: int, maximum: int) -> None:
        super().setRange(minimum, maximum)
        self._sync_timer()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self._anim_timer.isActive():
            self._anim_timer.stop()

    def _draw_striped_fill(self, painter: QPainter, fill_rect: QRectF, radius: float) -> None:
        if fill_rect.width() <= 1.0:
            return
        is_dark = self._is_dark()
        base_orange = QColor("#D49542" if is_dark else "#FFB84A")
        stripe_green = QColor("#2B875B" if is_dark else "#1F9D63")

        clip_path = QPainterPath()
        clip_path.addRoundedRect(fill_rect, radius, radius)
        painter.save()
        painter.setClipPath(clip_path)

        painter.fillRect(fill_rect, base_orange)

        period = 20.0
        stripe_w = 7.5
        h = fill_rect.height()
        start_x = fill_rect.left() - h - period + self._stripe_offset
        end_x = fill_rect.right() + h + period

        painter.setPen(Qt.NoPen)
        painter.setBrush(stripe_green)
        x = start_x
        while x < end_x:
            poly = QPolygonF([
                QRectF(x, fill_rect.top(), 0, 0).topLeft(),
                QRectF(x + stripe_w, fill_rect.top(), 0, 0).topLeft(),
                QRectF(x + stripe_w - h * 0.72, fill_rect.bottom(), 0, 0).topLeft(),
                QRectF(x - h * 0.72, fill_rect.bottom(), 0, 0).topLeft(),
            ])
            painter.drawPolygon(poly)
            x += period

        painter.restore()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = rect.height() / 2.0

        is_dark = self._is_dark()
        track_col = QColor("#1F2824" if is_dark else "#E5EDE9")
        border_col = QColor(255, 255, 255, 22) if is_dark else QColor("#D1DFD8")

        painter.setPen(border_col)
        painter.setBrush(track_col)
        painter.drawRoundedRect(rect, radius, radius)

        inner = rect.adjusted(0.5, 0.5, -0.5, -0.5)
        inner_r = inner.height() / 2.0

        if self.maximum() == 0:
            seg_w = max(48.0, inner.width() * 0.34)
            pos_x = inner.left() + (self._indeterminate_pos - 0.35) * inner.width()
            fill_rect = QRectF(pos_x, inner.top(), seg_w, inner.height()).intersected(inner)
            self._draw_striped_fill(painter, fill_rect, inner_r)
        else:
            span = max(1, self.maximum() - self.minimum())
            ratio = max(0.0, min(1.0, (self.value() - self.minimum()) / span))
            if ratio > 0.0:
                fill_w = max(inner.height(), inner.width() * ratio)
                fill_rect = QRectF(inner.left(), inner.top(), min(inner.width(), fill_w), inner.height())
                self._draw_striped_fill(painter, fill_rect, inner_r)

        painter.end()


class TransferProgressBar(QWidget):
    def __init__(
        self,
        idle_text: str = "Ready.",
        theme_getter: Optional[Callable[[], str]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._idle_text = idle_text

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.status_lbl = QLabel(idle_text)
        self.status_lbl.setProperty("class", "MutedText")
        self.pct_lbl = QLabel("")
        self.pct_lbl.setProperty("class", "ProgressPct")
        self.pct_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.pct_lbl.setVisible(False)
        top.addWidget(self.status_lbl, 1)
        top.addWidget(self.pct_lbl)
        lay.addLayout(top)

        self.bar = StripedProgressBar(theme_getter=theme_getter, bar_height=11, parent=self)
        self.bar.setVisible(False)
        lay.addWidget(self.bar)

    def start(self, message: str, indeterminate: bool = False) -> None:
        self.status_lbl.setText(message)
        self.bar.setVisible(True)
        if indeterminate:
            self.bar.setRange(0, 0)
            self.pct_lbl.setVisible(False)
        else:
            self.bar.setRange(0, 100)
            self.bar.setValue(0)
            self.pct_lbl.setText("0%")
            self.pct_lbl.setVisible(True)

    def update_progress(self, percent: float, message: str = "") -> None:
        if self.bar.maximum() == 0:
            self.bar.setRange(0, 100)
        val = max(0, min(100, int(round(percent))))
        self.bar.setVisible(True)
        self.bar.setValue(val)
        self.pct_lbl.setText(f"{val}%")
        self.pct_lbl.setVisible(True)
        if message:
            self.status_lbl.setText(message)

    def finish(self, message: str = "") -> None:
        self.bar.setRange(0, 100)
        self.bar.setValue(100)
        self.bar.setVisible(False)
        self.pct_lbl.setVisible(False)
        if message:
            self.status_lbl.setText(message)

    def set_text(self, message: str) -> None:
        self.status_lbl.setText(message)
