from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from app.core.application import ApplicationContext
from app.core.config import APP_VERSION
from app.domain.models.entities import DownloadEngineMode
from app.infrastructure.updates.update_checker import check_latest_github_release
from app.ui.qt_worker import run_in_qthread
from app.ui.theme_helpers import apply_card_elevation
from app.ui.tools_page import ToolsPage


class SettingsPage(QWidget):
    settings_saved = Signal()

    def __init__(self, ctx: ApplicationContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        cfg = ctx.config

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 12)
        outer.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        t_col = QVBoxLayout()
        t_col.setSpacing(2)
        t = QLabel("Settings")
        t.setProperty("class", "PageTitle")
        sub = QLabel(f"CandyBench - Genome Workbench v{APP_VERSION} · NCBI, parallel downloads, thresholds, and updates.")
        sub.setProperty("class", "PageSubtitle")
        t_col.addWidget(t)
        t_col.addWidget(sub)
        top.addLayout(t_col, 1)

        self.btn_check_upd = QPushButton("Check Updates")
        self.btn_check_upd.setProperty("class", "SecondaryBtn")
        self.btn_check_upd.clicked.connect(self._check_updates_now)

        btn_wiz = QPushButton("Setup Wizard")
        btn_wiz.setProperty("class", "SecondaryBtn")
        btn_wiz.clicked.connect(self._open_wizard)

        btn_tools = QPushButton("Manage CLI Tools...")
        btn_tools.setProperty("class", "SecondaryBtn")
        btn_tools.clicked.connect(self._open_tools_dialog)

        btn_save = QPushButton("Save Settings")
        btn_save.setProperty("class", "SuccessBtn")
        btn_save.clicked.connect(self._save)

        for b in (self.btn_check_upd, btn_wiz, btn_tools, btn_save):
            top.addWidget(b)
        outer.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        b_lay = QVBoxLayout(body)
        b_lay.setContentsMargins(0, 0, 6, 0)
        b_lay.setSpacing(10)

        c1 = QFrame()
        c1.setProperty("class", "Card")
        apply_card_elevation(c1, theme=self.ctx.config.theme, blur_radius=16.0, y_offset=2.0)
        f1 = QFormLayout(c1)
        f1.setSpacing(8)
        self.api_key = QLineEdit(ctx.config_manager.get_ncbi_api_key())
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText("Optional free NCBI API key (increases limit to 10 req/s)")
        self.email = QLineEdit(cfg.ncbi_email)
        self.default_db = QComboBox()
        self.default_db.addItems(["RefSeq", "GenBank"])
        self.default_db.setCurrentText(cfg.default_database)
        self.engine_combo = QComboBox()
        self.engine_combo.addItems(["automatic", "cli", "api"])
        self.engine_combo.setCurrentText(cfg.download_engine.value)
        self.max_dl_spin = QSpinBox()
        self.max_dl_spin.setRange(1, 6)
        self.max_dl_spin.setValue(min(6, max(1, cfg.max_concurrent_downloads)))
        f1.addRow("NCBI API Key:", self.api_key)
        f1.addRow("NCBI Contact Email:", self.email)
        f1.addRow("Default Database:", self.default_db)
        f1.addRow("Download Engine:", self.engine_combo)
        f1.addRow("Parallel Downloads:", self.max_dl_spin)
        b_lay.addWidget(c1)

        c2 = QFrame()
        c2.setProperty("class", "Card")
        apply_card_elevation(c2, theme=self.ctx.config.theme, blur_radius=16.0, y_offset=2.0)
        f2 = QFormLayout(c2)
        f2.setSpacing(8)
        self.blast_e = QLineEdit(str(cfg.blast_evalue))
        self.blast_id = QDoubleSpinBox(); self.blast_id.setRange(0, 100); self.blast_id.setValue(cfg.blast_min_identity)
        self.blast_cov = QDoubleSpinBox(); self.blast_cov.setRange(0, 100); self.blast_cov.setValue(cfg.blast_min_coverage)
        self.hmmer_e = QLineEdit(str(cfg.hmmer_evalue))
        self.hmmer_cov = QDoubleSpinBox(); self.hmmer_cov.setRange(0, 100); self.hmmer_cov.setValue(cfg.hmmer_min_coverage)
        f2.addRow("BLASTp E-value Threshold:", self.blast_e)
        f2.addRow("BLASTp Min Identity (%):", self.blast_id)
        f2.addRow("BLASTp Min Coverage (%):", self.blast_cov)
        f2.addRow("HMMER E-value Threshold:", self.hmmer_e)
        f2.addRow("HMMER Min Domain Coverage (%):", self.hmmer_cov)
        b_lay.addWidget(c2)

        c3 = QFrame()
        c3.setProperty("class", "Card")
        apply_card_elevation(c3, theme=self.ctx.config.theme, blur_radius=16.0, y_offset=2.0)
        f3 = QFormLayout(c3)
        f3.setSpacing(8)
        ws_row = QHBoxLayout()
        self.dl_dir = QLineEdit(cfg.downloads_dir)
        btn_br = QPushButton("Browse")
        btn_br.setProperty("class", "SecondaryBtn")
        btn_br.clicked.connect(self._browse_dl)
        ws_row.addWidget(self.dl_dir, 1)
        ws_row.addWidget(btn_br)
        self.timeout = QSpinBox(); self.timeout.setRange(10, 600); self.timeout.setValue(cfg.timeout_seconds)
        self.log_limit = QSpinBox(); self.log_limit.setRange(100, 50000); self.log_limit.setSingleStep(500); self.log_limit.setValue(cfg.log_max_entries)
        self.theme = QComboBox(); self.theme.addItems(["dark", "light"]); self.theme.setCurrentText(cfg.theme)
        self.chk_encrypt_local = QCheckBox("Encrypt workspace notes, metadata & query cache at rest (AES-256-GCM)")
        self.chk_encrypt_local.setChecked(cfg.encrypt_local_data)
        self.chk_auto_update = QCheckBox("Automatically check GitHub Releases for updates on startup")
        self.chk_auto_update.setChecked(cfg.auto_update_check)
        f3.addRow("Downloads Folder:", ws_row)
        f3.addRow("HTTP Timeout (sec):", self.timeout)
        f3.addRow("Max Stored Log Entries:", self.log_limit)
        f3.addRow("Theme:", self.theme)
        f3.addRow("", self.chk_encrypt_local)
        f3.addRow("", self.chk_auto_update)
        b_lay.addWidget(c3)
        b_lay.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

    def _browse_dl(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Downloads Folder", self.dl_dir.text())
        if d:
            self.dl_dir.setText(d)

    def _check_updates_now(self) -> None:
        self.btn_check_upd.setEnabled(False)
        self.btn_check_upd.setText("Checking...")

        def done(info):
            self.btn_check_upd.setEnabled(True)
            self.btn_check_upd.setText("Check Updates")
            if info is None:
                QMessageBox.information(self, "Up to Date", f"You are running the latest version (v{APP_VERSION}).")
            else:
                box = QMessageBox(self)
                box.setWindowTitle("Update Available")
                box.setText(f"New release {info.tag_name} is available (current: v{info.current_version}).")
                b_dl = box.addButton("Open Release Page", QMessageBox.ActionRole)
                box.addButton(QMessageBox.Ok)
                box.exec()
                if box.clickedButton() == b_dl:
                    QDesktopServices.openUrl(QUrl(info.release_url))

        def err(_msg):
            self.btn_check_upd.setEnabled(True)
            self.btn_check_upd.setText("Check Updates")
            QMessageBox.information(self, "Update Check", "Could not reach GitHub Releases right now.")

        run_in_qthread(self, lambda _emit: check_latest_github_release(APP_VERSION), done, err)

    def _open_wizard(self) -> None:
        from app.ui.setup_wizard import SetupWizard
        SetupWizard(self.ctx, self).exec()

    def _open_tools_dialog(self) -> None:
        from PySide6.QtWidgets import QDialog
        dlg = QDialog(self)
        dlg.setWindowTitle("Bioinformatics CLI Tools")
        dlg.resize(800, 460)
        lay = QVBoxLayout(dlg)
        lay.addWidget(ToolsPage(self.ctx, dlg))
        dlg.exec()

    def _save(self) -> None:
        cfg = self.ctx.config
        try:
            cfg.ncbi_email = self.email.text().strip()
            cfg.default_database = self.default_db.currentText()
            cfg.download_engine = DownloadEngineMode(self.engine_combo.currentText())
            cfg.max_concurrent_downloads = self.max_dl_spin.value()
            cfg.downloads_dir = self.dl_dir.text().strip()
            cfg.timeout_seconds = self.timeout.value()
            cfg.log_max_entries = self.log_limit.value()
            cfg.blast_evalue = float(self.blast_e.text())
            cfg.blast_min_identity = self.blast_id.value()
            cfg.blast_min_coverage = self.blast_cov.value()
            cfg.hmmer_evalue = float(self.hmmer_e.text())
            cfg.hmmer_min_coverage = self.hmmer_cov.value()
            cfg.theme = self.theme.currentText()
            cfg.encrypt_local_data = self.chk_encrypt_local.isChecked()
            cfg.auto_update_check = self.chk_auto_update.isChecked()
            self.ctx.config_manager.set_ncbi_api_key(self.api_key.text().strip())
            self.ctx.config_manager.save(cfg)
            self.ctx.reload_encryption_setting()
            self.ctx.repo.add_app_log("INFO", "settings", "Settings saved.", project_id=self.ctx.project_service.active_project_id)
            self.settings_saved.emit()
            QMessageBox.information(self, "Saved", "Settings updated.")
        except Exception as exc:
            QMessageBox.critical(self, "Invalid Setting", str(exc))
