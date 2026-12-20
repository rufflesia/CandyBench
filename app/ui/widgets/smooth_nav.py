from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QTimer, QVariantAnimation, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QPushButton, QStackedWidget, QWidget


class SmoothNavTray(QFrame):
    def __init__(self, theme_getter: Callable[[], str], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("NavPillTray")
        self._get_theme = theme_getter
        self._active_btn: Optional[QPushButton] = None
        self._pill_rect = QRectF()

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.setSpacing(4)
        self._layout.setAlignment(Qt.AlignVCenter)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)

    def add_nav_button(self, btn: QPushButton) -> None:
        btn.setFixedHeight(32)
        self._layout.addWidget(btn, 0, Qt.AlignVCenter)

    def _on_anim_value(self, value) -> None:
        if isinstance(value, QRectF):
            self._pill_rect = value
            self.update()

    def _target_rect(self) -> QRectF:
        if self._active_btn is None or not self._active_btn.isVisible():
            return QRectF()
        g = self._active_btn.geometry()
        return QRectF(float(g.x()), float(g.y()), float(g.width()), float(g.height()))

    def set_active_button(self, btn: QPushButton, animate: bool = True) -> None:
        self._active_btn = btn
        target = self._target_rect()
        if target.isEmpty():
            QTimer.singleShot(0, lambda: self.sync_pill(animate=False))
            return
        if not animate or self._pill_rect.isEmpty():
            self._anim.stop()
            self._pill_rect = target
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(QRectF(self._pill_rect))
        self._anim.setEndValue(target)
        self._anim.start()

    def sync_pill(self, animate: bool = False) -> None:
        if self._active_btn is not None:
            self.set_active_button(self._active_btn, animate=animate)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._active_btn is not None:
            self._anim.stop()
            self._pill_rect = self._target_rect()
            self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, lambda: self.sync_pill(animate=False))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._pill_rect.isEmpty():
            return
        is_dark = True
        try:
            is_dark = self._get_theme() != "light"
        except Exception:
            pass
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        if is_dark:
            fill = QColor(45, 138, 94, 72)
            border = QColor(134, 204, 167, 105)
        else:
            fill = QColor(255, 255, 255, 255)
            border = QColor(194, 226, 208, 255)
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(fill)
        rect = self._pill_rect.adjusted(0.5, 0.5, -0.5, -0.5)
        painter.drawRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)
        painter.end()


class SmoothStackedWidget(QStackedWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._fade_anim: Optional[QPropertyAnimation] = None
        self._fading_widget: Optional[QWidget] = None

    def _clear_fade(self) -> None:
        if self._fade_anim is not None:
            try:
                self._fade_anim.stop()
            except RuntimeError:
                pass
            self._fade_anim = None
        if self._fading_widget is not None:
            try:
                self._fading_widget.setGraphicsEffect(None)
            except RuntimeError:
                pass
            self._fading_widget = None

    def setCurrentIndexSmooth(self, idx: int, animate: bool = True) -> None:
        prev = self.currentIndex()
        self._clear_fade()
        super().setCurrentIndex(idx)
        if not animate or prev == idx or prev < 0 or not self.isVisible():
            return
        widget = self.currentWidget()
        if widget is None:
            return
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.68)
        widget.setGraphicsEffect(effect)
        self._fading_widget = widget

        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(145)
        anim.setStartValue(0.68)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(self._clear_fade)
        self._fade_anim = anim
        anim.start()
