from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSpinBox,
    QComboBox,
    QGraphicsDropShadowEffect,
    QLayout,
    QSlider,
    QWidget,
)


THEME_PALETTE = {
    "dark": {
        "success": "#6AC294",
        "info": "#7BC49F",
        "warning": "#DFAA5E",
        "danger": "#D97B76",
        "purple": "#D99A5B",
        "muted": "#8FA198",
        "accent": "#58B385",
        "orange": "#D49542",
    },
    "light": {
        "success": "#178351",
        "info": "#1F9D63",
        "warning": "#C27210",
        "danger": "#C0392B",
        "purple": "#B86B14",
        "muted": "#5C6B64",
        "accent": "#1F9D63",
        "orange": "#D98218",
    },
}


def theme_color(theme: str, role: str) -> QColor:
    pal = THEME_PALETTE["light" if theme == "light" else "dark"]
    return QColor(pal.get(role, pal["muted"]))


class WheelScrollGuard(QObject):
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Wheel and isinstance(obj, (QComboBox, QAbstractSpinBox, QSlider)):
            if isinstance(obj, QComboBox):
                view = obj.view()
                if view is not None and view.isVisible():
                    return False
            event.ignore()
            parent = obj.parentWidget()
            while parent is not None:
                if isinstance(parent, QAbstractScrollArea):
                    sb = parent.verticalScrollBar()
                    if sb is not None and sb.isVisible() and isinstance(event, QWheelEvent):
                        delta = event.angleDelta().y()
                        if delta != 0:
                            step = max(24, sb.singleStep() * 2)
                            sb.setValue(sb.value() - int((delta / 120.0) * step))
                    break
                parent = parent.parentWidget()
            return True
        return False


def install_wheel_scroll_guard(target: QObject) -> WheelScrollGuard:
    existing = getattr(target, "_bge_wheel_guard", None)
    if existing is not None:
        return existing
    guard = WheelScrollGuard(target)
    target.installEventFilter(guard)
    setattr(target, "_bge_wheel_guard", guard)
    return guard


def apply_card_elevation(
    widget: QWidget,
    theme: str = "dark",
    blur_radius: float = 18.0,
    y_offset: float = 3.0,
) -> QGraphicsDropShadowEffect:
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur_radius)
    effect.setXOffset(0.0)
    effect.setYOffset(y_offset)
    if theme == "light":
        effect.setColor(QColor(20, 46, 34, 22))
    else:
        effect.setColor(QColor(0, 0, 0, 72))
    widget.setGraphicsEffect(effect)
    widget.setProperty("bge_elevated", True)
    widget.setProperty("bge_blur", blur_radius)
    widget.setProperty("bge_yoff", y_offset)
    return effect


def refresh_widget_elevations(root: QWidget, theme: str) -> None:
    targets = [root] + root.findChildren(QWidget)
    for w in targets:
        if w.property("bge_elevated"):
            blur = float(w.property("bge_blur") or 18.0)
            yoff = float(w.property("bge_yoff") or 3.0)
            apply_card_elevation(w, theme=theme, blur_radius=blur, y_offset=yoff)


class FlowLayout(QLayout):
    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6) -> None:
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        self.clear()

    def clear(self) -> None:
        while self._items:
            item = self._items.pop()
            if item.widget():
                item.widget().deleteLater()

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientations:
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0

        for item in self._items:
            w = item.sizeHint().width()
            h = item.sizeHint().height()
            next_x = x + w + self._h_space
            if next_x - self._h_space > eff.right() and line_height > 0:
                x = eff.x()
                y += line_height + self._v_space
                next_x = x + w + self._h_space
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))
            x = next_x
            line_height = max(line_height, h)

        return y + line_height - rect.y() + m.bottom()
