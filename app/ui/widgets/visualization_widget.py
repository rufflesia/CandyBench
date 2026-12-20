from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from app.infrastructure.filesystem.shell_open import reveal_in_file_manager
from app.reporting.visualizer import (
    CONF_BAR_COLORS,
    HeatmapData,
    _cell_colors,
    export_svg,
    render_heatmap_svg,
    render_summary_charts_svg,
)


class HeatmapCanvas(QWidget):
    def __init__(self, theme_getter: Callable[[], str], parent=None) -> None:
        super().__init__(parent)
        self._get_theme = theme_getter
        self._data = HeatmapData()
        self._mode = "copy_number"
        self._left_margin = 230
        self._top_margin = 58
        self._cell_w = 74
        self._cell_h = 30
        self.setMouseTracking(True)

    def set_heatmap(self, data: HeatmapData, mode: str) -> None:
        self._data = data
        self._mode = mode
        n_rows = max(1, len(data.organisms))
        n_cols = max(1, len(data.families))
        w = max(580, self._left_margin + n_cols * self._cell_w + 30)
        h = max(150, self._top_margin + n_rows * self._cell_h + 46)
        self.setMinimumSize(w, h)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        d = self._data
        if not d.organisms or not d.families:
            return
        pos = event.position()
        c = int((pos.x() - self._left_margin) // self._cell_w)
        r = int((pos.y() - self._top_margin) // self._cell_h)
        if 0 <= r < len(d.organisms) and 0 <= c < len(d.families):
            cnt = d.counts[r][c]
            conf = d.confidences[r][c]
            wps = d.wp_lists[r][c]
            tip = (
                f"{d.organisms[r]} ({d.accessions[r]})\n"
                f"Family: {d.families[c]}\n"
                f"Copies: {cnt} · Confidence: {conf}\n"
                f"WP_ IDs: {wps}"
            )
            QToolTip.showText(event.globalPosition().toPoint(), tip, self)
        else:
            QToolTip.hideText()

    def paint_to(self, painter: QPainter, width: int, height: int) -> None:
        theme = self._get_theme()
        is_dark = theme == "dark"
        bg = QColor("#151B18" if is_dark else "#FFFFFF")
        fg = QColor("#E3EBE7" if is_dark else "#1C2621")
        muted = QColor("#8FA198" if is_dark else "#5C6C64")
        border = QColor("#24302A" if is_dark else "#E1E9E5")

        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(0, 0, width, height, bg)

        d = self._data
        if not d.organisms or not d.families:
            painter.setPen(muted)
            painter.setFont(QFont("Segoe UI", 10.5))
            painter.drawText(
                QRectF(18, 18, width - 36, 60),
                Qt.AlignLeft | Qt.AlignVCenter,
                "Select at least one genome and protein family to display the heatmap.",
            )
            return

        title_font = QFont("Segoe UI", 10, QFont.Bold)
        label_font = QFont("Segoe UI", 9.5)
        cell_font = QFont("Segoe UI", 9.5, QFont.Bold)

        painter.setFont(title_font)
        painter.setPen(fg)
        for c_i, fam in enumerate(d.families):
            x = self._left_margin + c_i * self._cell_w
            short_f = fam if len(fam) <= 10 else fam[:9] + "…"
            painter.drawText(QRectF(x, 12, self._cell_w, self._top_margin - 18), Qt.AlignCenter, short_f)

        for r_i, org in enumerate(d.organisms):
            y = self._top_margin + r_i * self._cell_h
            painter.setFont(label_font)
            painter.setPen(fg)
            short_o = org if len(org) <= 30 else org[:29] + "…"
            painter.drawText(QRectF(8, y, self._left_margin - 18, self._cell_h), Qt.AlignRight | Qt.AlignVCenter, short_o)

            for c_i in range(len(d.families)):
                x = self._left_margin + c_i * self._cell_w
                cnt = d.counts[r_i][c_i]
                fill_hex, txt_hex = _cell_colors(cnt, self._mode, theme)
                rect = QRectF(x + 2, y + 2, self._cell_w - 4, self._cell_h - 4)
                painter.setPen(QPen(border, 1))
                painter.setBrush(QColor(fill_hex))
                painter.drawRoundedRect(rect, 5, 5)

                cell_txt = ("✓" if cnt > 0 else "–") if self._mode == "presence" else str(cnt)
                painter.setFont(cell_font)
                painter.setPen(QColor(txt_hex))
                painter.drawText(rect, Qt.AlignCenter, cell_txt)

        legend_y = self._top_margin + len(d.organisms) * self._cell_h + 14
        items = (
            [("Absent (0)", _cell_colors(0, self._mode, theme)[0]), ("Present (≥1)", _cell_colors(1, self._mode, theme)[0])]
            if self._mode == "presence"
            else [
                ("0", _cell_colors(0, self._mode, theme)[0]),
                ("1 copy", _cell_colors(1, self._mode, theme)[0]),
                ("2 copies", _cell_colors(2, self._mode, theme)[0]),
                ("3+ copies", _cell_colors(3, self._mode, theme)[0]),
            ]
        )
        lx = self._left_margin
        painter.setFont(QFont("Segoe UI", 9))
        for lbl, col in items:
            painter.setPen(QPen(border, 1))
            painter.setBrush(QColor(col))
            painter.drawRoundedRect(QRectF(lx, legend_y, 14, 14), 4, 4)
            painter.setPen(muted)
            painter.drawText(QRectF(lx + 19, legend_y - 1, 74, 16), Qt.AlignLeft | Qt.AlignVCenter, lbl)
            lx += 92

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self.paint_to(p, self.width(), self.height())
        p.end()

    def export_high_dpi_png(self, output_path: Path, scale: int = 3) -> Path:
        w = max(self.minimumWidth(), self.width())
        h = max(self.minimumHeight(), self.height())
        img = QImage(w * scale, h * scale, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.scale(scale, scale)
        self.paint_to(p, w, h)
        p.end()
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_path), "PNG")
        return output_path


class SummaryChartsCanvas(QWidget):
    def __init__(self, theme_getter: Callable[[], str], parent=None) -> None:
        super().__init__(parent)
        self._get_theme = theme_getter
        self._data = HeatmapData()
        self.setMinimumSize(640, 196)

    def set_data(self, data: HeatmapData) -> None:
        self._data = data
        rows = max(len(data.family_prevalence), 4)
        self.setMinimumSize(640, 64 + rows * 30 + 18)
        self.update()

    def paint_to(self, painter: QPainter, width: int, height: int) -> None:
        theme = self._get_theme()
        is_dark = theme == "dark"
        bg = QColor("#151B18" if is_dark else "#FFFFFF")
        card = QColor("#1B231F" if is_dark else "#F6F9F7")
        fg = QColor("#E3EBE7" if is_dark else "#1C2621")
        muted = QColor("#8FA198" if is_dark else "#5C6C64")
        border = QColor("#28352E" if is_dark else "#E1E9E5")
        track = QColor("#232E28" if is_dark else "#E4ECE8")
        prev_fill = QColor("#3FA372" if is_dark else "#1F9D63")

        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(0, 0, width, height, bg)

        gap = 12
        half_w = max(260, (width - gap * 3) // 2)
        left_rect = QRectF(gap, 8, half_w, height - 16)
        right_rect = QRectF(gap * 2 + half_w, 8, half_w, height - 16)

        for r in (left_rect, right_rect):
            painter.setPen(QPen(border, 1))
            painter.setBrush(card)
            painter.drawRoundedRect(r, 10, 10)

        hdr_font = QFont("Segoe UI", 10, QFont.Bold)
        lbl_font = QFont("Segoe UI", 9)
        painter.setFont(hdr_font)
        painter.setPen(fg)
        painter.drawText(QRectF(left_rect.x() + 14, 16, half_w - 28, 22), Qt.AlignLeft | Qt.AlignVCenter, "Protein Family Prevalence")
        painter.drawText(QRectF(right_rect.x() + 14, 16, half_w - 28, 22), Qt.AlignLeft | Qt.AlignVCenter, "Evidence Confidence Breakdown")

        bar_x = left_rect.x() + 110
        bar_w = max(60.0, half_w - 196)
        for i, (fam, hit_g, tot_g) in enumerate(self._data.family_prevalence):
            y = 48 + i * 30
            pct = (hit_g / max(tot_g, 1)) * 100.0
            fill_w = (hit_g / max(tot_g, 1)) * bar_w
            painter.setFont(lbl_font)
            painter.setPen(fg)
            short_f = fam if len(fam) <= 12 else fam[:11] + "…"
            painter.drawText(QRectF(left_rect.x() + 14, y, 90, 18), Qt.AlignLeft | Qt.AlignVCenter, short_f)
            painter.setPen(Qt.NoPen)
            painter.setBrush(track)
            painter.drawRoundedRect(QRectF(bar_x, y + 3, bar_w, 13), 5, 5)
            if fill_w > 0:
                painter.setBrush(prev_fill)
                painter.drawRoundedRect(QRectF(bar_x, y + 3, fill_w, 13), 5, 5)
            painter.setPen(muted)
            painter.drawText(QRectF(bar_x + bar_w + 8, y, 76, 18), Qt.AlignLeft | Qt.AlignVCenter, f"{hit_g}/{tot_g} ({pct:.0f}%)")

        conf_order = ["CONFIRMED", "HIGH_CONFIDENCE", "POSSIBLE", "ANNOTATION_ONLY"]
        conf_vals = [(k, self._data.confidence_counts.get(k, 0)) for k in conf_order]
        max_c = max((v for _, v in conf_vals), default=1) or 1
        c_bar_x = right_rect.x() + 124
        c_bar_w = max(60.0, half_w - 178)
        for i, (tier, cnt) in enumerate(conf_vals):
            y = 48 + i * 30
            fill_w = (cnt / max_c) * c_bar_w if cnt > 0 else 0.0
            painter.setFont(lbl_font)
            painter.setPen(fg)
            painter.drawText(QRectF(right_rect.x() + 14, y, 106, 18), Qt.AlignLeft | Qt.AlignVCenter, tier.replace("_", " ").title())
            painter.setPen(Qt.NoPen)
            painter.setBrush(track)
            painter.drawRoundedRect(QRectF(c_bar_x, y + 3, c_bar_w, 13), 5, 5)
            if fill_w > 0:
                painter.setBrush(QColor(CONF_BAR_COLORS.get(tier, "#7A8B82")))
                painter.drawRoundedRect(QRectF(c_bar_x, y + 3, fill_w, 13), 5, 5)
            painter.setPen(muted)
            painter.drawText(QRectF(c_bar_x + c_bar_w + 8, y, 42, 18), Qt.AlignLeft | Qt.AlignVCenter, str(cnt))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self.paint_to(p, self.width(), self.height())
        p.end()

    def export_high_dpi_png(self, output_path: Path, scale: int = 3) -> Path:
        w = max(820, self.width())
        h = max(self.minimumHeight(), self.height())
        img = QImage(w * scale, h * scale, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.scale(scale, scale)
        self.paint_to(p, w, h)
        p.end()
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_path), "PNG")
        return output_path


class VisualizationPanel(QWidget):
    def __init__(self, theme_getter: Callable[[], str], reports_dir_getter: Callable[[], str], parent=None) -> None:
        super().__init__(parent)
        self._get_theme = theme_getter
        self._get_reports_dir = reports_dir_getter
        self._data = HeatmapData()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Heatmap Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Copy Number", "Presence / Absence"])
        self.mode_combo.currentIndexChanged.connect(self._redraw)
        bar.addWidget(self.mode_combo)
        bar.addStretch()

        btn_hm_svg = QPushButton("Heatmap SVG")
        btn_hm_svg.setProperty("class", "SecondaryBtn")
        btn_hm_svg.clicked.connect(self._export_heatmap_svg)

        btn_hm_png = QPushButton("Heatmap PNG (300 DPI)")
        btn_hm_png.setProperty("class", "SecondaryBtn")
        btn_hm_png.clicked.connect(self._export_heatmap_png)

        btn_ch_svg = QPushButton("Charts SVG")
        btn_ch_svg.setProperty("class", "SecondaryBtn")
        btn_ch_svg.clicked.connect(self._export_charts_svg)

        btn_ch_png = QPushButton("Charts PNG")
        btn_ch_png.setProperty("class", "SecondaryBtn")
        btn_ch_png.clicked.connect(self._export_charts_png)

        for b in (btn_hm_svg, btn_hm_png, btn_ch_svg, btn_ch_png):
            bar.addWidget(b)
        lay.addLayout(bar)

        hm_scroll = QScrollArea()
        hm_scroll.setWidgetResizable(True)
        hm_scroll.setFrameShape(QFrame.NoFrame)
        self.heatmap_canvas = HeatmapCanvas(theme_getter, self)
        hm_scroll.setWidget(self.heatmap_canvas)
        lay.addWidget(hm_scroll, 3)

        ch_scroll = QScrollArea()
        ch_scroll.setWidgetResizable(True)
        ch_scroll.setFrameShape(QFrame.NoFrame)
        ch_scroll.setMaximumHeight(248)
        self.charts_canvas = SummaryChartsCanvas(theme_getter, self)
        ch_scroll.setWidget(self.charts_canvas)
        lay.addWidget(ch_scroll, 2)

    def _current_mode(self) -> str:
        return "presence" if self.mode_combo.currentIndex() == 1 else "copy_number"

    def set_data(self, data: HeatmapData) -> None:
        self._data = data
        self._redraw()

    def _redraw(self) -> None:
        self.heatmap_canvas.set_heatmap(self._data, self._current_mode())
        self.charts_canvas.set_data(self._data)

    def _notify(self, path: str) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Export Complete")
        box.setText(f"Saved visualization to:\n{path}")
        btn = box.addButton("Show in Folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec()
        if box.clickedButton() == btn:
            reveal_in_file_manager(path)

    def _export_heatmap_svg(self) -> None:
        out, _ = QFileDialog.getSaveFileName(
            self, "Save Heatmap SVG", str(Path(self._get_reports_dir()) / "Protein_Heatmap.svg"), "SVG (*.svg)"
        )
        if out:
            svg = render_heatmap_svg(self._data, mode=self._current_mode(), theme=self._get_theme())
            export_svg(svg, Path(out))
            self._notify(out)

    def _export_heatmap_png(self) -> None:
        out, _ = QFileDialog.getSaveFileName(
            self, "Save Heatmap High-DPI PNG", str(Path(self._get_reports_dir()) / "Protein_Heatmap.png"), "PNG (*.png)"
        )
        if out:
            self.heatmap_canvas.export_high_dpi_png(Path(out), scale=3)
            self._notify(out)

    def _export_charts_svg(self) -> None:
        out, _ = QFileDialog.getSaveFileName(
            self, "Save Summary Charts SVG", str(Path(self._get_reports_dir()) / "Summary_Charts.svg"), "SVG (*.svg)"
        )
        if out:
            svg = render_summary_charts_svg(self._data, theme=self._get_theme())
            export_svg(svg, Path(out))
            self._notify(out)

    def _export_charts_png(self) -> None:
        out, _ = QFileDialog.getSaveFileName(
            self, "Save Summary Charts High-DPI PNG", str(Path(self._get_reports_dir()) / "Summary_Charts.png"), "PNG (*.png)"
        )
        if out:
            self.charts_canvas.export_high_dpi_png(Path(out), scale=3)
            self._notify(out)
