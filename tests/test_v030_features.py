from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.analysis.hmm import HmmerRunner, win_to_wsl_path
from app.core.application import ApplicationContext
from app.core.config import APP_VERSION
from app.domain.models.entities import DownloadJob, DownloadStatus, ProteinFamily
from app.infrastructure.downloads.download_manager import DownloadProgress, format_size, format_speed
from app.infrastructure.updates.update_checker import check_latest_github_release, is_newer_version, parse_version_tuple
from app.reporting.visualizer import build_heatmap_data, export_svg, render_heatmap_svg, render_summary_charts_svg


class TestV030Features(unittest.TestCase):
    def test_version_and_legacy_cleanup(self):
        from app.core.config import APP_DISPLAY_NAME, APP_NAME
        self.assertEqual(APP_VERSION, "0.3.9")
        self.assertEqual(APP_NAME, "CandyBench")
        self.assertEqual(APP_DISPLAY_NAME, "CandyBench - Genome Workbench")
        icons_dir = Path(__file__).resolve().parent.parent / "app" / "resources" / "icons"
        for fname in ("candy-workbench.ico", "candy-workbench.png", "candy-workbench-256.png"):
            self.assertTrue((icons_dir / fname).is_file(), f"Missing renamed icon: {fname}")
        ui_dir = Path(__file__).resolve().parent.parent / "app" / "ui"
        for legacy in ("explorer_page.py", "organism_page.py", "protein_page.py", "dashboard.py", "results_page.py"):
            self.assertFalse((ui_dir / legacy).exists(), f"Legacy file should be removed: {legacy}")

    def test_size_formatting_and_remaining_progress(self):
        self.assertEqual(format_size(512), "512 B")
        self.assertEqual(format_size(1536), "1.5 KB")
        self.assertEqual(format_size(250 * 1024), "250 KB")
        self.assertEqual(format_size(2.5 * 1024 * 1024), "2.50 MB")
        self.assertEqual(format_size(42 * 1024 * 1024), "42.0 MB")
        self.assertEqual(format_size(2 * 1024 * 1024 * 1024), "2.00 GB")
        self.assertEqual(format_speed(1024 * 500), "500 KB/s")

        dp = DownloadProgress(
            downloaded_bytes=1 * 1024 * 1024,
            total_bytes=4 * 1024 * 1024,
            speed_bps=512 * 1024,
            eta_seconds=6.0,
            percent=25.0,
        )
        self.assertEqual(dp.remaining_bytes, 3 * 1024 * 1024)
        summary = dp.format_summary("GCF_000006885.1")
        self.assertIn("1.00 MB / 4.00 MB", summary)
        self.assertIn("3.00 MB remaining", summary)
        self.assertIn("512 KB/s", summary)

        dp_kb = DownloadProgress(
            downloaded_bytes=200 * 1024,
            total_bytes=500 * 1024,
            speed_bps=100 * 1024,
            eta_seconds=3.0,
            percent=40.0,
        )
        summary_kb = dp_kb.format_summary()
        self.assertIn("200 KB / 500 KB", summary_kb)
        self.assertIn("300 KB remaining", summary_kb)

    def test_wsl2_hmmer_bridge_path_and_command(self):
        self.assertEqual(win_to_wsl_path(r"C:\Users\Yusuf\data\pf04012.hmm"), "/mnt/c/Users/Yusuf/data/pf04012.hmm")
        self.assertEqual(win_to_wsl_path("D:/genomes/test.faa"), "/mnt/d/genomes/test.faa")
        self.assertEqual(win_to_wsl_path("/tmp/already_posix.faa"), "/tmp/already_posix.faa")

        runner = HmmerRunner("wsl:/usr/bin/hmmsearch")
        self.assertTrue(runner.is_wsl_bridge())
        self.assertTrue(runner.is_available())
        cmd = runner.build_command(Path("/tmp/out.tblout"), 1e-5, Path("/tmp/p.hmm"), Path("/tmp/s.faa"))
        self.assertEqual(cmd[0], "wsl")
        self.assertEqual(cmd[1], "/usr/bin/hmmsearch")
        self.assertIn("--domtblout", cmd)

    def test_update_checker_semver_and_mocked_github(self):
        self.assertEqual(parse_version_tuple("v0.3.0"), (0, 3, 0))
        self.assertTrue(is_newer_version("0.3.0", "0.3.1"))
        self.assertTrue(is_newer_version("0.3.0", "v0.4.0"))
        self.assertFalse(is_newer_version("0.3.0", "v0.3.0"))
        self.assertFalse(is_newer_version("0.3.0", "0.2.9"))

        fake_release = {
            "tag_name": "v0.4.0",
            "name": "v0.4.0",
            "html_url": "https://github.com/rufflesia/CandyBench/releases/tag/v0.4.0",
            "published_at": "2026-12-25T10:00:00Z",
        }
        with patch("app.infrastructure.updates.update_checker._fetch_release_json", return_value=fake_release):
            upd = check_latest_github_release("0.3.0")
            self.assertIsNotNone(upd)
            self.assertEqual(upd.tag_name, "v0.4.0")

        with patch("app.infrastructure.updates.update_checker._fetch_release_json", return_value={"tag_name": "v0.3.0"}):
            self.assertIsNone(check_latest_github_release("0.3.0"))

    def test_parallel_downloads_retry_failed_and_heatmap_svg_visualization(self):
        sample_dir = Path(__file__).resolve().parent.parent / "sample_data"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ctx = ApplicationContext(config_dir=root / "cfg")
            proj = ctx.project_service.create_project("V030 Viz & Parallel", "", creator="Yusuf")

            _, asm1 = ctx.organism_service.register_organism_with_assembly(
                proj.id, "GCF_000006885.1",
                {"primary_accession": "GCF_000006885.1", "refseq_accession": "GCF_000006885.1",
                 "db_source": "RefSeq", "organism_name": "Streptococcus pneumoniae TIGR4", "taxonomy_id": 170187},
                db_source="RefSeq",
            )
            _, asm2 = ctx.organism_service.register_organism_with_assembly(
                proj.id, "GCF_000005845.2",
                {"primary_accession": "GCF_000005845.2", "refseq_accession": "GCF_000005845.2",
                 "db_source": "RefSeq", "organism_name": "Escherichia coli K-12", "taxonomy_id": 511145},
                db_source="RefSeq",
            )

            attempt_counts = {"GCF_000005845.2": 0}

            def fake_download_asm(acc, dest_dir, include_types_override=None, task_handle=None, on_progress=None):
                dest_dir = Path(dest_dir)
                dest_dir.mkdir(parents=True, exist_ok=True)
                if acc == "GCF_000005845.2":
                    attempt_counts[acc] += 1
                    if attempt_counts[acc] == 1:
                        raise RuntimeError("Simulated transient timeout")
                src = sample_dir / ("GCF_000006885.1_proteins.faa" if "6885" in acc else "GCF_000005845.2_proteins.faa")
                out = dest_dir / "protein.faa"
                shutil.copy2(src, out)
                sz = out.stat().st_size
                if on_progress:
                    on_progress(DownloadProgress(sz // 2, sz, 10240.0, 0.1, 50.0))
                    on_progress(DownloadProgress(sz, sz, 10240.0, 0.0, 100.0))
                return {"protein_fasta": out}, "api"

            ctx.ncbi_manager.download_assembly = MagicMock(side_effect=fake_download_asm)
            ctx.ncbi_manager.get_annotation_report = MagicMock(return_value=[])

            progress_msgs = []
            dl1 = ctx.workflow_service.download_project_assemblies(
                proj.id,
                max_workers=2,
                on_progress=lambda pct, msg: progress_msgs.append((pct, msg)),
            )
            self.assertEqual(dl1["total"], 2)
            self.assertEqual(dl1["succeeded"], 1)
            self.assertEqual(dl1["failed"], 1)
            self.assertTrue(len(progress_msgs) >= 2)

            retry_res = ctx.workflow_service.retry_failed_downloads(proj.id, max_workers=2)
            self.assertEqual(retry_res["total"], 1)
            self.assertEqual(retry_res["succeeded"], 1)
            self.assertEqual(retry_res["failed"], 0)

            f1 = ctx.repo.upsert_protein_family(ProteinFamily(project_id=proj.id, name="PspA", synonyms=["pspA"]))
            f2 = ctx.repo.upsert_protein_family(ProteinFamily(project_id=proj.id, name="rpoB", synonyms=[]))
            ctx.workflow_service.run_protein_analysis(proj.id, assembly_ids=[asm1.id, asm2.id], family_ids=[f1.id, f2.id])

            hm = build_heatmap_data(ctx.repo, proj.id, [asm1.id, asm2.id], ["PspA", "rpoB"])
            self.assertEqual(hm.total_genomes, 2)
            self.assertEqual(hm.families, ["PspA", "rpoB"])
            self.assertEqual(hm.counts[0], [1, 0])
            self.assertEqual(hm.counts[1], [0, 1])

            svg_copy = render_heatmap_svg(hm, mode="copy_number", theme="light")
            svg_pres = render_heatmap_svg(hm, mode="presence", theme="dark")
            svg_charts = render_summary_charts_svg(hm, theme="light")
            self.assertIn("<svg", svg_copy)
            self.assertIn("Streptococcus pneumoniae TIGR4", svg_copy)
            self.assertIn("Presence / Absence", svg_pres)
            self.assertIn("#1F9D63", svg_charts)
            self.assertIn("#57AC7D", svg_copy)
            self.assertIn("Protein Family Prevalence", svg_charts)

            out_svg = export_svg(svg_copy, root / "hm.svg")
            self.assertTrue(out_svg.exists())
            ctx.shutdown()
