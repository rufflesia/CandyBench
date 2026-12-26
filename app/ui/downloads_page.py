from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.application import ApplicationContext
from app.domain.models.entities import DownloadJob, DownloadStatus
from app.infrastructure.downloads.download_manager import format_size
from app.infrastructure.filesystem.shell_open import reveal_in_file_manager
from app.ui.qt_worker import run_in_qthread
from app.ui.theme_helpers import theme_color
from app.ui.widgets.transfer_progress import TransferProgressBar


ASSET_LABELS = {
    "assembly_package": "Genome Package",
    "protein_fasta": "Protein FASTA",
    "wp_protein_and_gene": "WP_ Protein + DNA",
    "wp_protein_and_genome": "WP_ + Full Genome",
    "project_export_zip": "Project ZIP",
    "project_export_folder": "Project Folder",
}

FORMAT_SHORT = {
    "SEQUENCE_REPORT": "SeqReport",
    "GENOME_FASTA": "Genome",
    "PROT_FASTA": "Protein",
    "CDS_FASTA": "CDS",
    "RNA_FASTA": "RNA",
    "GENOME_GFF": "GFF3",
    "GENOME_GBFF": "GBFF",
}


def format_asset_type(raw: str) -> str:
    if not raw:
        return "-"
    if raw in ASSET_LABELS:
        return ASSET_LABELS[raw]
    if "," in raw:
        parts = [FORMAT_SHORT.get(p.strip(), p.strip()) for p in raw.split(",") if p.strip()]
        parts = [p for p in parts if p != "SeqReport"] or parts
        return ", ".join(parts)
    return FORMAT_SHORT.get(raw, raw)


class DownloadsPage(QWidget):
    downloads_updated = Signal()

    def __init__(self, ctx: ApplicationContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._bio_jobs: List[DownloadJob] = []
        self._export_jobs: List[DownloadJob] = []
        self._busy = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        t_col = QVBoxLayout()
        t_col.setSpacing(2)
        t = QLabel("Downloads & Exports")
        t.setProperty("class", "PageTitle")
        sub = QLabel("Direct file locations for downloaded genomes, WP_ proteins, and project ZIP/folder exports.")
        sub.setProperty("class", "PageSubtitle")
        t_col.addWidget(t)
        t_col.addWidget(sub)
        hdr.addLayout(t_col, 1)

        self.btn_retry_failed = QPushButton("Retry Failed")
        self.btn_retry_failed.setProperty("class", "SuccessBtn")
        self.btn_retry_failed.clicked.connect(self._retry_failed)

        btn_open_root = QPushButton("Open Downloads Folder")
        btn_open_root.setProperty("class", "SecondaryBtn")
        btn_open_root.clicked.connect(lambda: reveal_in_file_manager(self.ctx.config.downloads_dir))

        btn_refresh = QPushButton("Refresh")
        btn_refresh.setProperty("class", "SecondaryBtn")
        btn_refresh.clicked.connect(self.refresh)

        hdr.addWidget(self.btn_retry_failed)
        hdr.addWidget(btn_open_root)
        hdr.addWidget(btn_refresh)
        root.addLayout(hdr)

        self.transfer_progress = TransferProgressBar("All downloads up to date.", theme_getter=lambda: self.ctx.config.theme)
        root.addWidget(self.transfer_progress)

        splitter = QSplitter(Qt.Vertical)

        p1 = QWidget()
        p1_lay = QVBoxLayout(p1)
        p1_lay.setContentsMargins(0, 0, 0, 2)
        p1_lay.setSpacing(5)
        p1_lbl = QLabel("Downloaded Genomes & WP_ Proteins")
        p1_lbl.setProperty("class", "SectionAccent")
        p1_lay.addWidget(p1_lbl)
        self.bio_table = self._make_table()
        p1_lay.addWidget(self.bio_table, 1)
        splitter.addWidget(p1)

        p2 = QWidget()
        p2_lay = QVBoxLayout(p2)
        p2_lay.setContentsMargins(0, 4, 0, 0)
        p2_lay.setSpacing(5)
        p2_lbl = QLabel("Project Exports (ZIP Archives & Exported Folders)")
        p2_lbl.setProperty("class", "SectionGreen")
        p2_lay.addWidget(p2_lbl)
        self.export_table = self._make_table()
        p2_lay.addWidget(self.export_table, 1)
        splitter.addWidget(p2)

        splitter.setSizes([310, 200])
        root.addWidget(splitter, 1)
        self.refresh()

    def _make_table(self) -> QTableWidget:
        tbl = QTableWidget(0, 8)
        tbl.setHorizontalHeaderLabels([
            "Item / Accession", "Type", "Size", "Status", "Path", "File Location", "Engine", "Action",
        ])
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(28)
        tbl.setAlternatingRowColors(True)
        tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        tbl.setSelectionBehavior(QTableWidget.SelectRows)
        tbl.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        tbl.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        tbl.setTextElideMode(Qt.ElideMiddle)

        hdr = tbl.horizontalHeader()
        hdr.setStretchLastSection(False)
        hdr.setMinimumSectionSize(52)
        for c in range(8):
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)

        tbl.setColumnWidth(0, 128)
        tbl.setColumnWidth(1, 130)
        tbl.setColumnWidth(2, 74)
        tbl.setColumnWidth(3, 86)
        tbl.setColumnWidth(4, 62)
        tbl.setColumnWidth(5, 360)
        tbl.setColumnWidth(6, 58)
        tbl.setColumnWidth(7, 112)
        return tbl

    def _resolve_job_path(self, job: DownloadJob) -> tuple[Optional[Path], bool]:
        if job.destination_path:
            p = Path(job.destination_path)
            if p.exists():
                return p, True
        if job.relative_path:
            rel_candidate = Path(self.ctx.config.data_dir) / job.relative_path
            if rel_candidate.exists():
                return rel_candidate, True
        return (Path(job.destination_path) if job.destination_path else None), False

    def _job_size_text(self, job: DownloadJob, resolved: Optional[Path], exists: bool) -> str:
        if job.total_bytes > 0:
            return format_size(job.total_bytes)
        if exists and resolved is not None:
            try:
                if resolved.is_file():
                    return format_size(resolved.stat().st_size)
                total = sum(f.stat().st_size for f in resolved.iterdir() if f.is_file())
                if total > 0:
                    return format_size(total)
            except OSError:
                pass
        return "-"

    def _populate_table(self, tbl: QTableWidget, jobs: List[DownloadJob]) -> None:
        tbl.setRowCount(len(jobs))
        theme = self.ctx.config.theme
        for i, job in enumerate(jobs):
            resolved, exists = self._resolve_job_path(job)
            acc_it = QTableWidgetItem(job.accession)
            acc_it.setToolTip(job.accession)
            tbl.setItem(i, 0, acc_it)

            type_disp = format_asset_type(job.asset_type)
            type_it = QTableWidgetItem(type_disp)
            type_it.setToolTip(job.asset_type)
            tbl.setItem(i, 1, type_it)

            tbl.setItem(i, 2, QTableWidgetItem(self._job_size_text(job, resolved, exists)))

            st_item = QTableWidgetItem(job.status.value)
            if job.status == DownloadStatus.COMPLETED:
                st_item.setForeground(theme_color(theme, "success"))
            elif job.status == DownloadStatus.FAILED:
                st_item.setForeground(theme_color(theme, "danger"))
                if job.error_message:
                    st_item.setToolTip(job.error_message)
            tbl.setItem(i, 3, st_item)

            path_state = QTableWidgetItem("OK" if exists else "Moved")
            path_state.setForeground(theme_color(theme, "success" if exists else "warning"))
            path_state.setToolTip("File/folder exists on disk" if exists else "Moved or missing — click Locate File")
            tbl.setItem(i, 4, path_state)

            loc_str = str(resolved) if resolved else (job.error_message or "-")
            loc_item = QTableWidgetItem(loc_str)
            loc_item.setToolTip(loc_str)
            tbl.setItem(i, 5, loc_item)

            tbl.setItem(i, 6, QTableWidgetItem(job.engine_used))

            if exists and resolved is not None:
                btn = QPushButton("Show in Folder")
                btn.setProperty("class", "LinkBtn")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, p=str(resolved): reveal_in_file_manager(p))
            else:
                btn = QPushButton("Locate File...")
                btn.setProperty("class", "LinkBtn")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, j=job: self._relocate_job(j))
            tbl.setCellWidget(i, 7, btn)

    def _retry_failed(self) -> None:
        if self._busy:
            return
        pid = self.ctx.project_service.active_project_id
        if not pid:
            return
        failed_cnt = sum(1 for j in self._bio_jobs if j.status == DownloadStatus.FAILED)
        if failed_cnt == 0:
            QMessageBox.information(self, "No Failed Downloads", "There are no failed downloads to retry.")
            return

        self._busy = True
        self.btn_retry_failed.setEnabled(False)
        self.transfer_progress.start(f"Retrying {failed_cnt} failed download(s) in parallel...")

        def work(emit_prog):
            return self.ctx.workflow_service.retry_failed_downloads(
                project_id=pid,
                max_workers=self.ctx.config.max_concurrent_downloads,
                on_progress=emit_prog,
            )

        def done(res):
            self._busy = False
            self.transfer_progress.finish(
                f"Retry finished: {res['succeeded']}/{res['total']} succeeded, {res['failed']} failed."
            )
            self.refresh()
            self.downloads_updated.emit()
            if res["failed"] > 0 and res.get("errors"):
                QMessageBox.warning(self, "Some Retries Failed", "\n".join(res["errors"][:8]))

        def err(msg):
            self._busy = False
            self.transfer_progress.finish(f"Retry error: {msg}")
            self.refresh()
            QMessageBox.critical(self, "Retry Error", msg)

        run_in_qthread(
            self,
            work,
            done,
            err,
            on_progress=lambda pct, msg: self.transfer_progress.update_progress(pct, msg),
        )

    def _relocate_job(self, job: DownloadJob) -> None:
        if job.id is None:
            return
        if job.asset_type.endswith("zip") or job.destination_path.endswith(".zip"):
            chosen, _ = QFileDialog.getOpenFileName(self, f"Locate {job.accession}", self.ctx.config.data_dir)
        else:
            chosen = QFileDialog.getExistingDirectory(self, f"Locate Folder for {job.accession}", self.ctx.config.data_dir)
        if not chosen:
            return
        p = Path(chosen)
        rel = None
        try:
            rel = str(p.resolve().relative_to(Path(self.ctx.config.data_dir).resolve()))
        except Exception:
            pass
        self.ctx.repo.update_download_path(job.id, str(p), rel)
        self.ctx.repo.add_app_log("INFO", "downloads", f"Relocated '{job.accession}' to {p}", project_id=job.project_id)
        self.refresh()

    def refresh(self) -> None:
        pid = self.ctx.project_service.active_project_id
        all_jobs = self.ctx.repo.list_downloads(pid)
        self._bio_jobs = [j for j in all_jobs if j.category != "export"]
        self._export_jobs = [j for j in all_jobs if j.category == "export"]
        self._populate_table(self.bio_table, self._bio_jobs)
        self._populate_table(self.export_table, self._export_jobs)

        failed_cnt = sum(1 for j in self._bio_jobs if j.status == DownloadStatus.FAILED)
        self.btn_retry_failed.setText(f"Retry Failed ({failed_cnt})" if failed_cnt > 0 else "Retry Failed")
        self.btn_retry_failed.setEnabled(failed_cnt > 0 and not self._busy)
        if not self._busy:
            if failed_cnt > 0:
                self.transfer_progress.set_text(f"{failed_cnt} failed download(s) ready to retry.")
            else:
                self.transfer_progress.set_text(
                    f"{len(self._bio_jobs)} download(s) · {len(self._export_jobs)} export(s)"
                )
