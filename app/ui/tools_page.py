from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.application import ApplicationContext
from app.domain.models.entities import ComponentStatus
from app.ui.qt_worker import run_in_qthread
from app.ui.theme_helpers import theme_color
from app.ui.widgets.transfer_progress import TransferProgressBar


class ToolsPage(QWidget):
    def __init__(self, ctx: ApplicationContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        t = QLabel("Component & Tool Manager")
        t.setProperty("class", "PageTitle")
        top.addWidget(t)
        top.addStretch()

        self.btn_install = QPushButton("Install / Update Selected")
        self.btn_rollback = QPushButton("Rollback Selected")
        self.btn_rollback.setProperty("class", "SecondaryBtn")
        self.btn_verify = QPushButton("Verify All")
        self.btn_verify.setProperty("class", "SecondaryBtn")
        self.btn_wizard = QPushButton("Re-run Setup Wizard")
        self.btn_wizard.setProperty("class", "SecondaryBtn")

        self.btn_install.clicked.connect(self._install)
        self.btn_rollback.clicked.connect(self._rollback)
        self.btn_verify.clicked.connect(lambda: self.refresh(verify_exec=True))
        self.btn_wizard.clicked.connect(self._open_wizard)

        for b in (self.btn_install, self.btn_rollback, self.btn_verify, self.btn_wizard):
            top.addWidget(b)
        layout.addLayout(top)

        self.transfer_progress = TransferProgressBar("Select an optional tool row and click Install / Update.", theme_getter=lambda: self.ctx.config.theme)
        layout.addWidget(self.transfer_progress)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Component", "Version", "Status", "Install Path", "SHA256", "Official Source"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        self.refresh()

    def refresh(self, verify_exec: bool = False) -> None:
        recs = self.ctx.component_manager.refresh_inventory(verify_exec=verify_exec)
        theme = self.ctx.config.theme
        self.table.setRowCount(len(recs))
        for i, r in enumerate(recs):
            self.table.setItem(i, 0, QTableWidgetItem(r.name))
            self.table.setItem(i, 1, QTableWidgetItem(r.version))
            st = QTableWidgetItem(r.status.value)
            if r.status == ComponentStatus.VERIFIED:
                st.setForeground(theme_color(theme, "success"))
            elif r.status == ComponentStatus.FAILED:
                st.setForeground(theme_color(theme, "danger"))
            self.table.setItem(i, 2, st)
            self.table.setItem(i, 3, QTableWidgetItem(r.install_path or "-"))
            self.table.setItem(i, 4, QTableWidgetItem((r.sha256 or "")[:16]))
            self.table.setItem(i, 5, QTableWidgetItem(r.download_url or "built-in"))

    def _sel(self):
        r = self.table.currentRow()
        return self.table.item(r, 0).text() if r >= 0 else None

    def _install(self) -> None:
        name = self._sel()
        if not name:
            QMessageBox.information(self, "Select Tool", "Please select a component row first.")
            return
        if not self.ctx.component_manager.is_supported_on_current_platform(name):
            hint = ""
            if name == "hmmer":
                hint = "\n\nOn Windows, install HMMER inside WSL2 (sudo apt install hmmer) and click 'Verify All' — the app detects WSL2 hmmsearch automatically."
            QMessageBox.information(
                self,
                "Platform Notice",
                f"'{name}' does not have an automated native binary for this platform.{hint}",
            )
            return

        self.btn_install.setEnabled(False)
        self.transfer_progress.start(f"Downloading {name}...")

        def work(emit):
            return self.ctx.component_manager.install_component(
                name,
                on_progress=lambda dp: emit(dp.percent, dp.format_summary(f"Downloading {name}")),
            )

        def done(rec):
            self.btn_install.setEnabled(True)
            self.transfer_progress.finish(f"Installed {rec.name} ({rec.status.value})")
            self.refresh()
            QMessageBox.information(self, "Installed", f"{rec.name} is now {rec.status.value}.\nLocation: {rec.install_path}")

        def err(msg):
            self.btn_install.setEnabled(True)
            self.transfer_progress.finish(f"Failed to install {name}: {msg}")
            self.refresh()
            QMessageBox.critical(self, "Installation Failed", msg)

        run_in_qthread(
            self,
            work,
            done,
            err,
            on_progress=lambda pct, msg: self.transfer_progress.update_progress(pct, msg),
        )

    def _rollback(self) -> None:
        name = self._sel()
        if name:
            ok = self.ctx.component_manager.rollback_component(name)
            self.refresh()
            QMessageBox.information(self, "Rollback", "Rolled back successfully." if ok else "No backup available.")

    def _open_wizard(self) -> None:
        from app.ui.setup_wizard import SetupWizard
        wiz = SetupWizard(self.ctx, self)
        wiz.exec()
        self.refresh()
