from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.application import ApplicationContext
from app.infrastructure.filesystem.shell_open import reveal_in_file_manager
from app.reporting.table_builder import (
    TableBuilderConfig,
    build_custom_table,
    export_custom_table_csv,
    export_custom_table_excel,
    export_custom_table_fasta,
)
from app.reporting.visualizer import build_heatmap_data
from app.ui.theme_helpers import apply_card_elevation
from app.ui.widgets.visualization_widget import VisualizationPanel


class TableBuilderPage(QWidget):
    def __init__(self, ctx: ApplicationContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._headers: List[str] = []
        self._rows: List[List[Any]] = []
        self._last_config: Optional[TableBuilderConfig] = None
        self._genome_list_expanded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(8)
        t_col = QVBoxLayout()
        t_col.setSpacing(2)
        t = QLabel("Table Builder & Visuals")
        t.setProperty("class", "PageTitle")
        self.mode_lbl = QLabel("Select genomes and proteins to generate custom tables, heatmaps, and FASTA bundles.")
        self.mode_lbl.setProperty("class", "PageSubtitle")
        t_col.addWidget(t)
        t_col.addWidget(self.mode_lbl)
        top.addLayout(t_col, 1)

        self.btn_toggle_cfg = QPushButton("Hide Options")
        self.btn_toggle_cfg.setProperty("class", "SecondaryBtn")
        self.btn_toggle_cfg.clicked.connect(self._toggle_options_panel)

        btn_fasta = QPushButton("Export FASTA")
        btn_fasta.setProperty("class", "SecondaryBtn")
        btn_fasta.clicked.connect(self._export_fasta)

        btn_csv = QPushButton("Export CSV")
        btn_csv.setProperty("class", "SecondaryBtn")
        btn_csv.clicked.connect(self._export_csv)

        btn_xlsx = QPushButton("Export Excel")
        btn_xlsx.setProperty("class", "SuccessBtn")
        btn_xlsx.clicked.connect(self._export_xlsx)

        for b in (self.btn_toggle_cfg, btn_fasta, btn_csv, btn_xlsx):
            top.addWidget(b)
        root.addLayout(top)

        self.splitter = QSplitter(Qt.Horizontal)

        self.cfg_scroll = QScrollArea()
        self.cfg_scroll.setWidgetResizable(True)
        self.cfg_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.cfg_scroll.setMaximumWidth(410)
        self.cfg_scroll.setMinimumWidth(295)
        self.cfg_scroll.setFrameShape(QFrame.NoFrame)

        cfg_panel = QFrame()
        cfg_panel.setProperty("class", "Card")
        apply_card_elevation(cfg_panel, theme=self.ctx.config.theme, blur_radius=16.0, y_offset=2.0)
        cl = QVBoxLayout(cfg_panel)
        cl.setSpacing(8)

        g_bar = QHBoxLayout()
        g_bar.setSpacing(5)
        g_hdr = QLabel("1. Select Genomes")
        g_hdr.setProperty("class", "SectionAccent")
        self.genome_sel_badge = QLabel("0 / 0")
        self.genome_sel_badge.setProperty("class", "BadgePill")
        self.btn_expand_genomes = QPushButton("Expand")
        self.btn_expand_genomes.setProperty("class", "LinkBtn")
        self.btn_expand_genomes.clicked.connect(self._toggle_genome_list_height)
        g_bar.addWidget(g_hdr)
        g_bar.addWidget(self.genome_sel_badge)
        g_bar.addStretch()
        g_bar.addWidget(self.btn_expand_genomes)
        cl.addLayout(g_bar)

        gf_row = QHBoxLayout()
        gf_row.setSpacing(5)
        self.genome_filter_edit = QLineEdit()
        self.genome_filter_edit.setPlaceholderText("Filter genomes by name, accession, or DB...")
        self.genome_filter_edit.textChanged.connect(self._filter_genome_list)
        btn_g_all = QPushButton("All")
        btn_g_all.setProperty("class", "SecondaryBtn")
        btn_g_all.clicked.connect(lambda: self._check_visible(self.genome_list, True))
        btn_g_none = QPushButton("None")
        btn_g_none.setProperty("class", "SecondaryBtn")
        btn_g_none.clicked.connect(lambda: self._check_visible(self.genome_list, False))
        gf_row.addWidget(self.genome_filter_edit, 1)
        gf_row.addWidget(btn_g_all)
        gf_row.addWidget(btn_g_none)
        cl.addLayout(gf_row)

        sort_row = QHBoxLayout()
        sort_row.setSpacing(6)
        sort_lbl = QLabel("Sort:")
        sort_lbl.setProperty("class", "MutedText")
        self.sort_combo = QComboBox()
        self.sort_combo.addItems([
            "Default Order",
            "Organism (A → Z)",
            "Organism (Z → A)",
            "Accession (A → Z)",
        ])
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        sort_row.addWidget(sort_lbl)
        sort_row.addWidget(self.sort_combo, 1)
        cl.addLayout(sort_row)

        self.genome_list = QListWidget()
        self.genome_list.setMinimumHeight(230)
        self.genome_list.setMaximumHeight(320)
        self.genome_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.genome_list.itemChanged.connect(self.rebuild_preview)
        cl.addWidget(self.genome_list)

        m_hdr = QLabel("2. Genome Metadata Columns")
        m_hdr.setProperty("class", "SectionAccent")
        cl.addWidget(m_hdr)
        self.chk_ncbi_id = QCheckBox("NCBI ID / Accession"); self.chk_ncbi_id.setChecked(True)
        self.chk_db = QCheckBox("Database (RefSeq/GenBank)"); self.chk_db.setChecked(True)
        self.chk_org = QCheckBox("Organism Name"); self.chk_org.setChecked(True)
        self.chk_taxid = QCheckBox("Taxonomy ID")
        self.chk_level = QCheckBox("Assembly Level"); self.chk_level.setChecked(True)
        self.chk_size = QCheckBox("Genome Size")
        self.chk_date = QCheckBox("Access Date")
        for chk in (self.chk_ncbi_id, self.chk_db, self.chk_org, self.chk_taxid, self.chk_level, self.chk_size, self.chk_date):
            chk.toggled.connect(self.rebuild_preview)
            cl.addWidget(chk)

        f_bar = QHBoxLayout()
        f_hdr = QLabel("3. Protein Families")
        f_hdr.setProperty("class", "SectionGreen")
        btn_f_all = QPushButton("All")
        btn_f_all.setProperty("class", "SecondaryBtn")
        btn_f_all.clicked.connect(lambda: self._check_visible(self.family_list, True))
        btn_f_none = QPushButton("None")
        btn_f_none.setProperty("class", "SecondaryBtn")
        btn_f_none.clicked.connect(lambda: self._check_visible(self.family_list, False))
        f_bar.addWidget(f_hdr)
        f_bar.addStretch()
        f_bar.addWidget(btn_f_all)
        f_bar.addWidget(btn_f_none)
        cl.addLayout(f_bar)

        self.family_list = QListWidget()
        self.family_list.setMinimumHeight(110)
        self.family_list.setMaximumHeight(170)
        self.family_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.family_list.itemChanged.connect(self.rebuild_preview)
        cl.addWidget(self.family_list)

        p_bar = QHBoxLayout()
        p_hdr = QLabel("4. Protein & Genomic Columns")
        p_hdr.setProperty("class", "SectionGreen")
        btn_p_all = QPushButton("All")
        btn_p_all.setProperty("class", "SecondaryBtn")
        btn_p_all.clicked.connect(lambda: self._set_protein_cols(True))
        btn_p_none = QPushButton("None")
        btn_p_none.setProperty("class", "SecondaryBtn")
        btn_p_none.clicked.connect(lambda: self._set_protein_cols(False))
        p_bar.addWidget(p_hdr)
        p_bar.addStretch()
        p_bar.addWidget(btn_p_all)
        p_bar.addWidget(btn_p_none)
        cl.addLayout(p_bar)

        self.chk_prot_family = QCheckBox("Protein Family"); self.chk_prot_family.setChecked(True)
        self.chk_prot_name = QCheckBox("Protein Name"); self.chk_prot_name.setChecked(True)
        self.chk_prot_wp = QCheckBox("WP_ Accession"); self.chk_prot_wp.setChecked(True)
        self.chk_prot_gene = QCheckBox("Gene"); self.chk_prot_gene.setChecked(True)
        self.chk_prot_locus = QCheckBox("Locus Tag"); self.chk_prot_locus.setChecked(True)
        self.chk_prot_type = QCheckBox("Gene Type"); self.chk_prot_type.setChecked(True)
        self.chk_prot_ori = QCheckBox("Orientation (+/-)"); self.chk_prot_ori.setChecked(True)
        self.chk_prot_loc = QCheckBox("Genomic Location"); self.chk_prot_loc.setChecked(True)
        self.chk_prot_len = QCheckBox("Length (aa)"); self.chk_prot_len.setChecked(True)
        self.chk_prot_hyp = QCheckBox("Hypothetical"); self.chk_prot_hyp.setChecked(True)
        self.chk_prot_method = QCheckBox("Method"); self.chk_prot_method.setChecked(True)
        self.chk_prot_conf = QCheckBox("Confidence"); self.chk_prot_conf.setChecked(True)
        self.chk_prot_scores = QCheckBox("BLAST / HMM Scores (Id%, Cov%, E)")

        self._protein_col_checks = [
            self.chk_prot_family,
            self.chk_prot_name,
            self.chk_prot_wp,
            self.chk_prot_gene,
            self.chk_prot_locus,
            self.chk_prot_type,
            self.chk_prot_ori,
            self.chk_prot_loc,
            self.chk_prot_len,
            self.chk_prot_hyp,
            self.chk_prot_method,
            self.chk_prot_conf,
            self.chk_prot_scores,
        ]
        for chk in self._protein_col_checks:
            chk.toggled.connect(self.rebuild_preview)
            cl.addWidget(chk)

        l_hdr = QLabel("5. Layout & Value Format")
        l_hdr.setProperty("class", "SectionAccent")
        cl.addWidget(l_hdr)

        cl.addWidget(QLabel("Table Layout:"))
        self.layout_mode = QComboBox()
        self.layout_mode.addItems([
            "Auto (1 Genome: Detail / Multi: Matrix)",
            "Protein Detail Rows (1 Row per Hit)",
            "Genome Matrix (1 Row per Genome)",
        ])
        self.layout_mode.currentIndexChanged.connect(self.rebuild_preview)
        cl.addWidget(self.layout_mode)

        cl.addWidget(QLabel("Matrix Cell Value:"))
        self.val_mode = QComboBox()
        self.val_mode.addItems(["WP_ Accession", "Protein Name", "Both (Name [WP_])", "Present / Absent"])
        self.val_mode.currentIndexChanged.connect(self.rebuild_preview)
        cl.addWidget(self.val_mode)

        cl.addWidget(QLabel("Multi-Protein Layout:"))
        self.multi_mode = QComboBox()
        self.multi_mode.addItems(["Separate Columns per Protein", "Copies + '/' Separated WP_ IDs"])
        self.multi_mode.currentIndexChanged.connect(self.rebuild_preview)
        cl.addWidget(self.multi_mode)
        cl.addStretch()

        self.cfg_scroll.setWidget(cfg_panel)
        self.splitter.addWidget(self.cfg_scroll)

        self.right_tabs = QTabWidget()

        tbl_tab = QWidget()
        tt_lay = QVBoxLayout(tbl_tab)
        tt_lay.setContentsMargins(10, 10, 10, 10)
        tt_lay.setSpacing(8)

        tbl_bar = QHBoxLayout()
        tbl_bar.setSpacing(8)
        self.table_filter_edit = QLineEdit()
        self.table_filter_edit.setPlaceholderText("Filter rows by organism, accession, WP_ ID, gene, or locus tag...")
        self.table_filter_edit.textChanged.connect(self._filter_table_rows)

        self.table_count_badge = QLabel("0 rows × 0 cols")
        self.table_count_badge.setProperty("class", "BadgePill")

        btn_autofit = QPushButton("Auto-Fit")
        btn_autofit.setProperty("class", "SecondaryBtn")
        btn_autofit.clicked.connect(self._autofit_columns)

        tbl_bar.addWidget(self.table_filter_edit, 1)
        tbl_bar.addWidget(self.table_count_badge)
        tbl_bar.addWidget(btn_autofit)
        tt_lay.addLayout(tbl_bar)

        self.preview_table = QTableWidget(0, 0)
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.verticalHeader().setDefaultSectionSize(29)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.preview_table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.preview_table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.preview_table.setSortingEnabled(True)
        self.preview_table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.preview_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.preview_table.customContextMenuRequested.connect(self._open_table_context_menu)
        self.preview_table.cellDoubleClicked.connect(self._copy_cell_on_double_click)
        tt_lay.addWidget(self.preview_table, 1)

        self.table_hint_lbl = QLabel("Tip: Click column headers to sort · Double-click a cell to copy · Right-click for row/column copy.")
        self.table_hint_lbl.setProperty("class", "MutedText")
        tt_lay.addWidget(self.table_hint_lbl)

        self.right_tabs.addTab(tbl_tab, "Table Preview")

        self.vis_panel = VisualizationPanel(
            theme_getter=lambda: self.ctx.config.theme,
            reports_dir_getter=lambda: self.ctx.config.reports_dir,
            parent=self,
        )
        self.right_tabs.addTab(self.vis_panel, "Heatmap & Summary Charts")

        self.splitter.addWidget(self.right_tabs)
        self.splitter.setSizes([350, 830])
        root.addWidget(self.splitter, 1)

    def _toggle_options_panel(self) -> None:
        vis = not self.cfg_scroll.isVisible()
        self.cfg_scroll.setVisible(vis)
        self.btn_toggle_cfg.setText("Hide Options" if vis else "Show Options")

    def _toggle_genome_list_height(self) -> None:
        self._genome_list_expanded = not self._genome_list_expanded
        if self._genome_list_expanded:
            self.genome_list.setMinimumHeight(400)
            self.genome_list.setMaximumHeight(520)
            self.btn_expand_genomes.setText("Compact")
        else:
            self.genome_list.setMinimumHeight(230)
            self.genome_list.setMaximumHeight(320)
            self.btn_expand_genomes.setText("Expand")

    def _current_sort_order(self) -> str:
        orders = ["default", "organism_asc", "organism_desc", "accession_asc"]
        return orders[self.sort_combo.currentIndex()]

    def _on_sort_changed(self) -> None:
        checked_ids = [
            int(self.genome_list.item(i).data(Qt.UserRole))
            for i in range(self.genome_list.count())
            if self.genome_list.item(i).checkState() == Qt.Checked
        ]
        self.load_selection(checked_ids)

    def _filter_genome_list(self) -> None:
        q = self.genome_filter_edit.text().strip().lower()
        for i in range(self.genome_list.count()):
            it = self.genome_list.item(i)
            it.setHidden(bool(q) and q not in it.text().lower())

    def load_selection(self, preselected_assembly_ids: Optional[List[int]] = None) -> None:
        pid = self.ctx.project_service.active_project_id
        if not pid:
            return
        from app.reporting.table_builder import sort_assemblies_list
        asms = sort_assemblies_list(self.ctx.repo.list_assemblies(pid), self._current_sort_order())
        pre_set = set(preselected_assembly_ids) if preselected_assembly_ids is not None else {a.id for a in asms if a.id is not None}

        self.genome_list.blockSignals(True)
        self.genome_list.clear()
        for a in asms:
            it = QListWidgetItem(f"{a.organism_name or a.primary_accession} ({a.primary_accession}) [{a.db_source}]")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if a.id in pre_set else Qt.Unchecked)
            it.setData(Qt.UserRole, a.id)
            it.setToolTip(f"{a.organism_name or a.primary_accession}\n{a.primary_accession} · {a.db_source}")
            self.genome_list.addItem(it)
        self.genome_list.blockSignals(False)
        self._filter_genome_list()

        fams = self.ctx.repo.list_protein_families(pid)
        self.family_list.blockSignals(True)
        self.family_list.clear()
        for f in fams:
            it = QListWidgetItem(f.name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.family_list.addItem(it)
        self.family_list.blockSignals(False)
        self.rebuild_preview()

    def refresh(self) -> None:
        pid = self.ctx.project_service.active_project_id
        if not pid:
            self.genome_list.clear()
            self.family_list.clear()
            self.rebuild_preview()
            return
        db_ids = {a.id for a in self.ctx.repo.list_assemblies(pid) if a.id is not None}
        ui_ids = {int(self.genome_list.item(i).data(Qt.UserRole)) for i in range(self.genome_list.count())}
        db_fams = [f.name for f in self.ctx.repo.list_protein_families(pid)]
        ui_fams = [self.family_list.item(i).text() for i in range(self.family_list.count())]
        if db_ids != ui_ids or db_fams != ui_fams:
            still_checked = [
                int(self.genome_list.item(i).data(Qt.UserRole))
                for i in range(self.genome_list.count())
                if self.genome_list.item(i).checkState() == Qt.Checked
                and int(self.genome_list.item(i).data(Qt.UserRole)) in db_ids
            ]
            self.load_selection(still_checked if ui_ids else None)
        else:
            self.rebuild_preview()

    def _check_visible(self, lw: QListWidget, checked: bool) -> None:
        lw.blockSignals(True)
        state = Qt.Checked if checked else Qt.Unchecked
        for i in range(lw.count()):
            it = lw.item(i)
            if not it.isHidden():
                it.setCheckState(state)
        lw.blockSignals(False)
        self.rebuild_preview()

    def _set_protein_cols(self, checked: bool) -> None:
        for chk in self._protein_col_checks:
            chk.blockSignals(True)
            chk.setChecked(checked)
            chk.blockSignals(False)
        self.rebuild_preview()

    def _current_config(self) -> TableBuilderConfig:
        asm_ids = [
            int(self.genome_list.item(i).data(Qt.UserRole))
            for i in range(self.genome_list.count())
            if self.genome_list.item(i).checkState() == Qt.Checked
        ]
        fam_names = [
            self.family_list.item(i).text()
            for i in range(self.family_list.count())
            if self.family_list.item(i).checkState() == Qt.Checked
        ]
        layout_modes = ["auto", "detail", "matrix"]
        val_modes = ["wp_accession", "protein_name", "both", "presence"]
        multi_modes = ["separate", "copies_slash"]

        return TableBuilderConfig(
            assembly_ids=asm_ids,
            family_names=fam_names,
            include_ncbi_id=self.chk_ncbi_id.isChecked(),
            include_db_source=self.chk_db.isChecked(),
            include_organism=self.chk_org.isChecked(),
            include_taxid=self.chk_taxid.isChecked(),
            include_level=self.chk_level.isChecked(),
            include_genome_size=self.chk_size.isChecked(),
            include_access_date=self.chk_date.isChecked(),
            include_protein_family=self.chk_prot_family.isChecked(),
            include_protein_name=self.chk_prot_name.isChecked(),
            include_wp_accession=self.chk_prot_wp.isChecked(),
            include_gene=self.chk_prot_gene.isChecked(),
            include_locus_tag=self.chk_prot_locus.isChecked(),
            include_gene_type=self.chk_prot_type.isChecked(),
            include_orientation=self.chk_prot_ori.isChecked(),
            include_genomic_location=self.chk_prot_loc.isChecked(),
            include_length=self.chk_prot_len.isChecked(),
            include_hypothetical=self.chk_prot_hyp.isChecked(),
            include_method=self.chk_prot_method.isChecked(),
            include_confidence=self.chk_prot_conf.isChecked(),
            include_scores=self.chk_prot_scores.isChecked(),
            layout_mode=layout_modes[self.layout_mode.currentIndex()],
            protein_value_mode=val_modes[self.val_mode.currentIndex()],
            multi_protein_mode=multi_modes[self.multi_mode.currentIndex()],
            sort_order=self._current_sort_order(),
        )

    def rebuild_preview(self) -> None:
        pid = self.ctx.project_service.active_project_id
        if not pid:
            return
        cfg = self._current_config()
        self._last_config = cfg
        self.genome_sel_badge.setText(f"{len(cfg.assembly_ids)} / {self.genome_list.count()}")

        if not cfg.assembly_ids:
            self._headers, self._rows = [], []
            self.preview_table.setSortingEnabled(False)
            self.preview_table.setRowCount(0)
            self.preview_table.setColumnCount(0)
            self.table_count_badge.setText("0 rows × 0 cols")
            self.mode_lbl.setText("Check at least one genome on the left to build your table.")
            self.vis_panel.set_data(build_heatmap_data(self.ctx.repo, pid, [], []))
            return

        mode, headers, rows = build_custom_table(self.ctx.repo, pid, cfg)
        self._headers, self._rows = headers, rows
        if mode == "single_genome":
            mode_desc = f"Detail Rows ({len(rows)} Protein Hits × {len(headers)} Columns)"
        else:
            mode_desc = f"Genome Matrix ({len(cfg.assembly_ids)} Genomes × {len(headers)} Columns)"
        self.mode_lbl.setText(mode_desc)

        self.preview_table.setSortingEnabled(False)
        self.preview_table.setColumnCount(len(headers))
        self.preview_table.setHorizontalHeaderLabels(headers)
        self.preview_table.setRowCount(len(rows))
        for r_i, row in enumerate(rows):
            for c_i, val in enumerate(row):
                txt = str(val)
                item = QTableWidgetItem(txt)
                item.setToolTip(txt)
                self.preview_table.setItem(r_i, c_i, item)
        self.preview_table.setSortingEnabled(True)

        self._autofit_columns()
        self._filter_table_rows()

        hm_data = build_heatmap_data(self.ctx.repo, pid, cfg.assembly_ids, cfg.family_names, sort_order=cfg.sort_order)
        self.vis_panel.set_data(hm_data)

    def _autofit_columns(self) -> None:
        hdr = self.preview_table.horizontalHeader()
        for c in range(self.preview_table.columnCount()):
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)
        self.preview_table.resizeColumnsToContents()
        for c in range(self.preview_table.columnCount()):
            w = self.preview_table.columnWidth(c)
            if w < 88:
                self.preview_table.setColumnWidth(c, 88)
            elif w > 290:
                self.preview_table.setColumnWidth(c, 290)

    def _filter_table_rows(self) -> None:
        q = self.table_filter_edit.text().strip().lower()
        visible = 0
        cols = self.preview_table.columnCount()
        for r in range(self.preview_table.rowCount()):
            if not q:
                self.preview_table.setRowHidden(r, False)
                visible += 1
                continue
            txt = " ".join(
                (self.preview_table.item(r, c).text() if self.preview_table.item(r, c) else "")
                for c in range(cols)
            ).lower()
            hide = q not in txt
            self.preview_table.setRowHidden(r, hide)
            if not hide:
                visible += 1
        self.table_count_badge.setText(f"{visible} rows × {cols} cols")

    def _copy_cell_on_double_click(self, row: int, col: int) -> None:
        it = self.preview_table.item(row, col)
        if it is not None:
            QApplication.clipboard().setText(it.text())
            self.table_hint_lbl.setText(f"Copied cell to clipboard: {it.text()[:64]}")

    def _open_table_context_menu(self, pos) -> None:
        idx = self.preview_table.indexAt(pos)
        if not idx.isValid():
            return
        r, c = idx.row(), idx.column()
        menu = QMenu(self)
        act_cell = menu.addAction("Copy Cell")
        act_row = menu.addAction("Copy Row (TSV)")
        act_col = menu.addAction("Copy Column")
        menu.addSeparator()
        act_fit = menu.addAction("Auto-Fit Columns")

        chosen = menu.exec(self.preview_table.viewport().mapToGlobal(pos))
        if chosen == act_cell:
            it = self.preview_table.item(r, c)
            if it:
                QApplication.clipboard().setText(it.text())
        elif chosen == act_row:
            vals = [
                self.preview_table.item(r, cc).text() if self.preview_table.item(r, cc) else ""
                for cc in range(self.preview_table.columnCount())
            ]
            QApplication.clipboard().setText("\t".join(vals))
        elif chosen == act_col:
            vals = [
                self.preview_table.item(rr, c).text() if self.preview_table.item(rr, c) else ""
                for rr in range(self.preview_table.rowCount())
                if not self.preview_table.isRowHidden(rr)
            ]
            QApplication.clipboard().setText("\n".join(vals))
        elif chosen == act_fit:
            self._autofit_columns()

    def _export_fasta(self) -> None:
        pid = self.ctx.project_service.active_project_id
        if not pid or not self._last_config or not self._last_config.assembly_ids:
            QMessageBox.information(self, "Select Genomes", "Select at least one genome to export FASTA.")
            return
        out, _ = QFileDialog.getSaveFileName(
            self,
            "Export Table Sequences (FASTA)",
            str(Path(self.ctx.config.reports_dir) / "Custom_Proteins.fasta"),
            "FASTA (*.fasta *.faa)",
        )
        if not out:
            return
        try:
            saved_path, count, warnings = export_custom_table_fasta(self.ctx.repo, pid, self._last_config, Path(out))
            extra = ("\n\nNotes:\n• " + "\n• ".join(warnings[:6])) if warnings else ""
            self._notify_saved(str(saved_path), f"Exported {count} FASTA sequence(s) to:\n{saved_path}{extra}")
        except Exception as exc:
            QMessageBox.warning(self, "FASTA Export Failed", str(exc))

    def _export_csv(self) -> None:
        if not self._headers:
            return
        out, _ = QFileDialog.getSaveFileName(
            self, "Export Table CSV", str(Path(self.ctx.config.reports_dir) / "Custom_Genome_Table.csv"), "CSV (*.csv)"
        )
        if out:
            export_custom_table_csv(self._headers, self._rows, Path(out))
            self._notify_saved(out)

    def _export_xlsx(self) -> None:
        if not self._headers:
            return
        out, _ = QFileDialog.getSaveFileName(
            self, "Export Table Excel", str(Path(self.ctx.config.reports_dir) / "Custom_Genome_Table.xlsx"), "Excel (*.xlsx)"
        )
        if out:
            export_custom_table_excel(self._headers, self._rows, Path(out))
            self._notify_saved(out)

    def _notify_saved(self, path: str, message: Optional[str] = None) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Export Complete")
        box.setText(message or f"Custom table saved to:\n{path}")
        btn = box.addButton("Show in Folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec()
        if box.clickedButton() == btn:
            reveal_in_file_manager(path)
