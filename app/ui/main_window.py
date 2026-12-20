from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from app.bootstrap import load_stylesheet
from app.core.application import ApplicationContext
from app.core.config import APP_DISPLAY_NAME, APP_VERSION
from app.infrastructure.updates.update_checker import UpdateInfo, check_latest_github_release
from app.ui.dialogs.resume_dialog import ResumeSessionDialog
from app.ui.downloads_page import DownloadsPage
from app.ui.files_page import FilesPage
from app.ui.logs_page import LogsPage
from app.ui.project_launcher import ProjectLauncherDialog
from app.ui.project_showcase_page import ProjectShowcasePage
from app.ui.qt_worker import run_in_qthread
from app.ui.search_page import SearchPage
from app.ui.settings_page import SettingsPage
from app.ui.table_builder_page import TableBuilderPage
from app.ui.theme_helpers import apply_card_elevation, install_wheel_scroll_guard, refresh_widget_elevations
from app.ui.widgets.smooth_nav import SmoothNavTray, SmoothStackedWidget


TOP_TABS = [
    ("Project", 0),
    ("Search", 1),
    ("Files", 2),
    ("Downloads", 3),
    ("Logs", 4),
    ("Settings", 5),
]


class MainWindow(QMainWindow):
    def __init__(self, ctx: ApplicationContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._update_info: Optional[UpdateInfo] = None
        self.setWindowTitle(f"{APP_DISPLAY_NAME} {APP_VERSION}")
        self.setMinimumSize(980, 640)
        self.resize(1220, 760)

        app = QApplication.instance()
        if app is not None:
            install_wheel_scroll_guard(app)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopNavBar")
        topbar.setFixedHeight(56)
        apply_card_elevation(topbar, theme=self.ctx.config.theme, blur_radius=14.0, y_offset=2.0)
        tb_lay = QHBoxLayout(topbar)
        tb_lay.setContentsMargins(18, 8, 18, 8)
        tb_lay.setSpacing(10)

        icon_lbl = QLabel()
        icon_file = Path(__file__).parent.parent / "resources" / "icons" / "candy-workbench.png"
        if icon_file.exists():
            pm = QPixmap(str(icon_file)).scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            icon_lbl.setPixmap(pm)
            tb_lay.addWidget(icon_lbl)

        self.proj_title_lbl = QLabel("Project")
        self.proj_title_lbl.setProperty("class", "BrandTitle")
        self.proj_title_lbl.setMaximumWidth(210)
        tb_lay.addWidget(self.proj_title_lbl)

        tb_lay.addSpacing(8)

        self.nav_tray = SmoothNavTray(theme_getter=lambda: self.ctx.config.theme)
        self.nav_tray.setFixedHeight(40)

        self.nav_buttons: List[QPushButton] = []
        for label, idx in TOP_TABS:
            btn = QPushButton(label)
            btn.setProperty("class", "TopNavBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self.switch_tab(i))
            self.nav_tray.add_nav_button(btn)
            self.nav_buttons.append(btn)

        self.btn_table_tab = QPushButton("Table Builder")
        self.btn_table_tab.setProperty("class", "TopNavBtn")
        self.btn_table_tab.setCursor(Qt.PointingHandCursor)
        self.btn_table_tab.setVisible(False)
        self.btn_table_tab.clicked.connect(lambda: self.switch_tab(6))
        self.nav_tray.add_nav_button(self.btn_table_tab)
        self.nav_buttons.append(self.btn_table_tab)

        tb_lay.addWidget(self.nav_tray, 0, Qt.AlignVCenter)
        tb_lay.addStretch()

        self.btn_switch_proj = QPushButton("Switch Project")
        self.btn_switch_proj.setProperty("class", "SecondaryBtn")
        self.btn_switch_proj.setCursor(Qt.PointingHandCursor)
        self.btn_switch_proj.clicked.connect(self._switch_project)
        tb_lay.addWidget(self.btn_switch_proj)
        root.addWidget(topbar)

        self.update_banner = QFrame()
        self.update_banner.setObjectName("UpdateBanner")
        ub_lay = QHBoxLayout(self.update_banner)
        ub_lay.setContentsMargins(18, 5, 18, 5)
        ub_lay.setSpacing(10)
        self.update_lbl = QLabel("")
        self.update_lbl.setProperty("class", "SectionGreen")
        self.btn_open_release = QPushButton("Download Update")
        self.btn_open_release.setProperty("class", "SuccessBtn")
        self.btn_open_release.clicked.connect(self._open_update_url)
        btn_dismiss_upd = QPushButton("Dismiss")
        btn_dismiss_upd.setProperty("class", "LinkBtn")
        btn_dismiss_upd.clicked.connect(lambda: self.update_banner.setVisible(False))
        ub_lay.addWidget(self.update_lbl, 1)
        ub_lay.addWidget(self.btn_open_release)
        ub_lay.addWidget(btn_dismiss_upd)
        self.update_banner.setVisible(False)
        root.addWidget(self.update_banner)

        self.stack = SmoothStackedWidget()
        self.project_page = ProjectShowcasePage(ctx)
        self.search_page = SearchPage(ctx)
        self.files_page = FilesPage(ctx)
        self.downloads_page = DownloadsPage(ctx)
        self.logs_page = LogsPage(ctx)
        self.settings_page = SettingsPage(ctx)
        self.table_builder_page = TableBuilderPage(ctx)

        self.pages = [
            self.project_page,
            self.search_page,
            self.files_page,
            self.downloads_page,
            self.logs_page,
            self.settings_page,
            self.table_builder_page,
        ]
        for p in self.pages:
            self.stack.addWidget(p)
        root.addWidget(self.stack, 1)

        self.project_page.project_updated.connect(self._update_project_header)
        self.project_page.open_files_requested.connect(lambda: self.switch_tab(2))
        self.search_page.files_added.connect(self._on_search_files_added)
        self.files_page.files_updated.connect(self._update_project_header)
        self.files_page.add_new_requested.connect(lambda: self.switch_tab(1))
        self.files_page.create_table_requested.connect(self._open_table_builder)
        self.settings_page.settings_saved.connect(self._apply_theme)

        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(self._shortcut_search)
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(self._shortcut_find_protein)
        QShortcut(QKeySequence("Ctrl+E"), self).activated.connect(self._shortcut_export)

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("Ready  ·  Ctrl+K Search  ·  Ctrl+F Find Protein  ·  Ctrl+E Export  ·  Tab Accept Suggestion")
        self._update_project_header()
        self.switch_tab(0, animate=False)
        QTimer.singleShot(300, self._check_resume)
        if self.ctx.config.auto_update_check:
            QTimer.singleShot(1400, self._check_for_updates_async)

    def _update_project_header(self) -> None:
        proj = self.ctx.project_service.get_active_project()
        if proj:
            self.proj_title_lbl.setText(proj.name)
            self.setWindowTitle(f"{proj.name} — {APP_DISPLAY_NAME} {APP_VERSION}")

    def switch_tab(self, idx: int, animate: bool = True) -> None:
        self.stack.setCurrentIndexSmooth(idx, animate=animate)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("class", "TopNavBtnActive" if i == idx else "TopNavBtn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if 0 <= idx < len(self.nav_buttons):
            self.nav_tray.set_active_button(self.nav_buttons[idx], animate=animate)
        page = self.pages[idx]
        if hasattr(page, "refresh"):
            page.refresh()

    def _on_search_files_added(self) -> None:
        self._update_project_header()
        self.switch_tab(2)

    def _open_table_builder(self, assembly_ids: List[int]) -> None:
        self.btn_table_tab.setVisible(True)
        self.table_builder_page.load_selection(assembly_ids)
        self.switch_tab(6)

    def _switch_project(self) -> None:
        dlg = ProjectLauncherDialog(self.ctx, self)
        if dlg.exec() == QDialog.Accepted:
            self._update_project_header()
            self.switch_tab(0)

    def _apply_theme(self) -> None:
        app = QApplication.instance()
        if app:
            app.setStyleSheet(load_stylesheet(self.ctx.config.theme))
        refresh_widget_elevations(self, self.ctx.config.theme)
        self.nav_tray.update()
        cur = self.pages[self.stack.currentIndex()]
        if hasattr(cur, "refresh"):
            cur.refresh()

    def _check_for_updates_async(self) -> None:
        run_in_qthread(
            self,
            lambda _emit: check_latest_github_release(APP_VERSION),
            self._on_update_checked,
            lambda _err: None,
        )

    def _on_update_checked(self, info: Optional[UpdateInfo]) -> None:
        if info is None:
            return
        self.show_update_banner(info)

    def show_update_banner(self, info: UpdateInfo) -> None:
        self._update_info = info
        self.update_lbl.setText(
            f"New version available: {info.tag_name} (current v{info.current_version})"
        )
        self.btn_open_release.setText(f"Download {info.tag_name}")
        self.update_banner.setVisible(True)

    def _open_update_url(self) -> None:
        if self._update_info and self._update_info.release_url:
            QDesktopServices.openUrl(QUrl(self._update_info.release_url))

    def _shortcut_search(self) -> None:
        self.switch_tab(1)
        self.search_page.focus_search_input()

    def _shortcut_find_protein(self) -> None:
        self.switch_tab(2)
        self.files_page.focus_find_protein()

    def _shortcut_export(self) -> None:
        self.switch_tab(0)
        self.project_page.trigger_quick_export()

    def _check_resume(self) -> None:
        summary = self.ctx.repo.get_recovery_summary(self.ctx.project_service.active_project_id)
        if summary["has_resumable_work"]:
            dlg = ResumeSessionDialog(summary, self)
            if dlg.exec() and dlg.selected_action in (dlg.ACTION_RESUME, dlg.ACTION_RESTART):
                self.switch_tab(3 if (summary["incomplete_downloads"] or summary["failed_downloads"]) else 2)
