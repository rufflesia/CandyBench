from __future__ import annotations

import os
import unittest

try:
    import PySide6  # noqa: F401
    HAS_PYSIDE6 = True
except ImportError:
    HAS_PYSIDE6 = False


@unittest.skipUnless(HAS_PYSIDE6, "GUI smoke test skipped: PySide6 not installed in this headless environment")
class TestGuiSmoke(unittest.TestCase):
    def test_v2_launcher_main_window_virtual_proteins_and_tab_ghost(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import tempfile
        from pathlib import Path
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QApplication
        from app.bootstrap import load_stylesheet
        from app.core.application import ApplicationContext
        from app.domain.models.entities import DownloadJob, DownloadStatus
        from app.infrastructure.updates.update_checker import UpdateInfo
        from app.reporting.visualizer import HeatmapData
        from app.ui.dialogs.protein_search_dialog import ProteinSearchDialog, parse_protein_queries
        from app.ui.main_window import MainWindow
        from app.ui.project_launcher import ProjectLauncherDialog
        from app.ui.setup_wizard import SetupWizard

        parsed = parse_protein_queries("rpoB, gyrA\nPspA: pneumococcal surface protein A, pspA")
        self.assertEqual([p[0] for p in parsed], ["rpoB", "gyrA", "PspA"])

        app = QApplication.instance() or QApplication([])
        self.assertIn("TopNavBar", load_stylesheet("dark"))
        self.assertIn("TopNavBar", load_stylesheet("light"))
        self.assertIn("NavPillTray", load_stylesheet("dark"))
        self.assertIn("NavPillTray", load_stylesheet("light"))
        self.assertNotIn("border-bottom: 2px solid", load_stylesheet("dark"))
        self.assertNotIn("border-bottom: 2px solid", load_stylesheet("light"))

        with tempfile.TemporaryDirectory() as td:
            ctx = ApplicationContext(config_dir=Path(td))
            ctx.config.auto_update_check = False
            wiz = launcher = win = dlg = None
            try:
                from app.ui.widgets.transfer_progress import StripedProgressBar
                pb_test = StripedProgressBar(theme_getter=lambda: ctx.config.theme, bar_height=14)
                pb_test.setRange(0, 100)
                pb_test.setValue(40)
                pb_test.close()

                wiz = SetupWizard(ctx)
                self.assertEqual(len(wiz.pageIds()), 5)
                wiz._enter_install_step([])
                self.assertTrue(wiz._install_ready_to_advance)

                launcher = ProjectLauncherDialog(ctx)
                self.assertGreaterEqual(launcher.proj_list.count(), 1)

                win = MainWindow(ctx)
                from app.ui.widgets.smooth_nav import SmoothNavTray, SmoothStackedWidget
                self.assertIsInstance(win.nav_tray, SmoothNavTray)
                self.assertIsInstance(win.stack, SmoothStackedWidget)
                win.switch_tab(1, animate=True)
                win.switch_tab(2, animate=True)
                win.switch_tab(0, animate=False)
                self.assertEqual(len(win.pages), 7)

                # Test Update Banner display
                win.show_update_banner(UpdateInfo("0.3.0", "0.4.0", "v0.4.0", "https://example.org/release"))
                self.assertFalse(win.update_banner.isHidden())

                win.search_page.query_edit.setText("psp")
                tab_ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Tab, Qt.NoModifier)
                handled = win.search_page.query_edit.event(tab_ev)
                self.assertTrue(handled)
                self.assertEqual(win.search_page.query_edit.text(), "PspA")

                _, asm = ctx.organism_service.register_organism_with_assembly(
                    ctx.project_service.active_project_id,
                    "GCF_000006885.1",
                    {"primary_accession": "GCF_000006885.1", "db_source": "RefSeq", "organism_name": "Streptococcus pneumoniae TIGR4", "taxonomy_id": 170187},
                    db_source="RefSeq",
                )
                bulk_prots = [
                    {
                        "id": i + 1,
                        "project_id": ctx.project_service.active_project_id,
                        "assembly_id": asm.id,
                        "protein_accession": f"WP_{100000 + i}.1",
                        "wp_accession": f"WP_{100000 + i}.1",
                        "protein_name": "pneumococcal surface protein A" if i == 42 else f"hypothetical protein {i}",
                        "description": "",
                        "gene_name": "pspA" if i == 42 else None,
                        "locus_tag": None,
                        "length": 300,
                        "is_hypothetical": int(i != 42),
                        "sequence_file": None,
                        "organism_name": "Streptococcus pneumoniae TIGR4",
                        "assembly_accession": "GCF_000006885.1",
                    }
                    for i in range(2500)
                ]
                win.files_page.protein_model.set_data(bulk_prots, {})
                self.assertEqual(win.files_page.protein_model.rowCount(), 2500)
                win.files_page.protein_proxy.set_filter_query("pspA")
                self.assertEqual(win.files_page.protein_proxy.rowCount(), 1)
                self.assertGreaterEqual(win.files_page.protein_view.columnWidth(1), 180)
                self.assertGreaterEqual(win.downloads_page.bio_table.columnWidth(5), 200)

                ctx.repo.upsert_download_job(DownloadJob(
                    project_id=ctx.project_service.active_project_id,
                    assembly_id=asm.id,
                    accession="WP_000419283.1",
                    asset_type="wp_protein_and_gene",
                    category="protein",
                    destination_path=str(Path(td)),
                    status=DownloadStatus.COMPLETED,
                ))
                win.files_page.refresh()
                win.downloads_page.refresh()
                self.assertEqual(win.files_page.db_combo.itemText(0), "All")
                self.assertEqual(win.files_page.genome_table.rowCount(), 1)
                self.assertTrue(hasattr(win.search_page, "btn_retry_failed"))
                self.assertTrue(hasattr(win.table_builder_page, "sort_combo"))
                win.files_page.chk_gen_all.setChecked(True)
                ctx.repo.delete_assemblies([asm.id])
                win.files_page.refresh()
                self.assertEqual(win.files_page.genome_table.rowCount(), 0)
                self.assertFalse(win.files_page.chk_gen_all.isChecked())
                self.assertEqual(win.files_page.code_file_combo.count(), 0)
                self.assertEqual(win.files_page.seq_report_table.rowCount(), 0)
                self.assertEqual(win.files_page.gff_table.rowCount(), 0)
                win.table_builder_page.refresh()
                self.assertEqual(win.table_builder_page.genome_list.count(), 0)
                self.assertTrue(hasattr(win.settings_page, "chk_encrypt_local"))
                self.assertTrue(hasattr(win.project_page, "btn_enc_backup"))
                self.assertTrue(hasattr(win.project_page, "chk_encrypt_zip"))
                self.assertEqual(win.downloads_page.bio_table.rowCount(), 1)

                # Test Table Builder + VisualizationPanel high-DPI PNG rendering
                win.table_builder_page.load_selection([asm.id])
                self.assertGreaterEqual(win.table_builder_page.genome_list.minimumHeight(), 220)
                from PySide6.QtCore import QPointF
                from PySide6.QtGui import QWheelEvent
                from app.ui.widgets.transfer_progress import StripedProgressBar
                self.assertIsInstance(win.downloads_page.transfer_progress.bar, StripedProgressBar)
                win.search_page.db_combo.setCurrentIndex(0)
                wheel_ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPointF(0, 0).toPoint(), QPointF(0, -120).toPoint(), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
                QApplication.sendEvent(win.search_page.db_combo, wheel_ev)
                self.assertEqual(win.search_page.db_combo.currentIndex(), 0)
                hm = HeatmapData(
                    organisms=["S. pneumoniae TIGR4"],
                    accessions=["GCF_000006885.1"],
                    families=["PspA"],
                    counts=[[1]],
                    confidences=[["ANNOTATION_ONLY"]],
                    wp_lists=[["WP_000419283.1"]],
                    family_prevalence=[("PspA", 1, 1)],
                    confidence_counts={"ANNOTATION_ONLY": 1},
                    total_genomes=1,
                    total_matches=1,
                )
                win.table_builder_page.vis_panel.set_data(hm)
                png_out = win.table_builder_page.vis_panel.heatmap_canvas.export_high_dpi_png(Path(td) / "hm.png", scale=2)
                self.assertTrue(png_out.exists())

                dlg = ProteinSearchDialog(ctx, ctx.project_service.active_project_id, [asm], win)
            finally:
                for w in (dlg, launcher, win, wiz):
                    if w is not None:
                        w.close()
                ctx.shutdown()

    def test_qthread_callbacks_always_run_on_gui_main_thread(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QEventLoop, QThread, QTimer
        from PySide6.QtWidgets import QApplication, QWidget
        from app.ui.qt_worker import run_in_qthread

        app = QApplication.instance() or QApplication([])
        gui_thread = app.thread()
        host = QWidget()
        loop = QEventLoop()

        observed = {"worker_thread": None, "progress_thread": None, "finished_thread": None, "result": None}

        def bg_work(emit):
            observed["worker_thread"] = QThread.currentThread()
            emit(50.0, "halfway")
            return "ok"

        def on_prog(pct, msg):
            observed["progress_thread"] = QThread.currentThread()

        def on_done(res):
            observed["finished_thread"] = QThread.currentThread()
            observed["result"] = res
            loop.quit()

        def on_err(err):
            loop.quit()
            self.fail(f"Unexpected worker error: {err}")

        t = run_in_qthread(host, bg_work, on_done, on_err, on_progress=on_prog)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        t.wait(2000)

        self.assertEqual(observed["result"], "ok")
        self.assertNotEqual(observed["worker_thread"], gui_thread)
        self.assertEqual(observed["progress_thread"], gui_thread)
        self.assertEqual(observed["finished_thread"], gui_thread)
        host.close()
