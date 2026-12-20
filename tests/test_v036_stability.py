from __future__ import annotations

import io
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.analysis.blast import BlastHit, BlastpRunner
from app.analysis.hmm import HmmerRunner, parse_hmmer_domtblout
from app.analysis.protein_dictionary import ProteinDictionary
from app.analysis.protein_search import flag_length_outliers, search_proteins_by_annotation
from app.core.application import ApplicationContext
from app.domain.models.entities import MatchConfidence, MatchMethod, Protein, ProteinFamily, ProteinMatch
from app.infrastructure.downloads.download_manager import ResumableDownloader
from app.infrastructure.ncbi.api_engine import NCBIAPIEngine, RateLimiter
from app.infrastructure.tools.component_manager import SecurityError


class TestV036Stability(unittest.TestCase):
    def test_https_only_and_tar_symlink_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = ApplicationContext(config_dir=Path(td))
            try:
                cm = ctx.component_manager
                self.assertFalse(cm.is_url_trusted("http://eddylab.org/software/hmmer/hmmer-3.4.tar.gz"))
                self.assertTrue(cm.is_url_trusted("https://eddylab.org/software/hmmer/hmmer-3.4.tar.gz"))
                self.assertFalse(cm.is_url_trusted("https://evil.example.com/tool.tar.gz"))

                tar_path = Path(td) / "evil.tar.gz"
                with tarfile.open(tar_path, "w:gz") as tf:
                    info = tarfile.TarInfo(name="escape_link")
                    info.type = tarfile.SYMTYPE
                    info.linkname = "/etc/passwd"
                    tf.addfile(info)

                dest = Path(td) / "extract"
                dest.mkdir()
                with tarfile.open(tar_path, "r:gz") as tf:
                    with self.assertRaises(SecurityError):
                        cm._safe_extract_tar(tf, dest)
            finally:
                ctx.shutdown()

    def test_thread_local_sessions_and_shared_rate_limiter_backoff(self):
        eng = NCBIAPIEngine(api_key_getter=lambda: "", email_getter=lambda: "test@example.org")
        dl = ResumableDownloader()

        barrier = threading.Barrier(2)
        lock = threading.Lock()
        api_sessions = []
        dl_sessions = []

        def worker():
            s_api = eng.session
            s_dl = dl.session
            barrier.wait(timeout=5.0)
            with lock:
                api_sessions.append(s_api)
                dl_sessions.append(s_dl)

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        try:
            self.assertEqual(len(api_sessions), 2)
            self.assertEqual(len(dl_sessions), 2)
            self.assertIsNot(api_sessions[0], api_sessions[1])
            self.assertIsNot(dl_sessions[0], dl_sessions[1])
        finally:
            for s in api_sessions + dl_sessions:
                s.close()

        rl = RateLimiter(calls_per_second=100.0)
        rl.backoff(0.25)
        t0 = time.monotonic()
        rl.acquire()
        self.assertGreaterEqual(time.monotonic() - t0, 0.2)

    def test_blastp_bidirectional_coverage_rejects_short_fragment(self):
        fam = ProteinFamily(id=1, project_id=1, name="PspA/IM30", identity_threshold=40.0, coverage_threshold=60.0, evalue_threshold=1e-5)
        prot_short = Protein(id=1, project_id=1, assembly_id=1, protein_accession="WP_000001.1", wp_accession="WP_000001.1", protein_name="large protein", length=450)
        prot_full = Protein(id=2, project_id=1, assembly_id=1, protein_accession="WP_000002.1", wp_accession="WP_000002.1", protein_name="PspA/IM30 family protein", length=240)

        hits = [
            BlastHit(qseqid="ref1", sseqid="WP_000001.1", pident=92.0, align_len=60, qlen=60, slen=450, evalue=1e-30, bitscore=120.0),
            BlastHit(qseqid="ref2", sseqid="WP_000002.1", pident=85.0, align_len=220, qlen=235, slen=240, evalue=1e-80, bitscore=340.0),
        ]
        self.assertAlmostEqual(hits[0].query_coverage, 100.0)
        self.assertLess(hits[0].subject_coverage, 20.0)
        self.assertLess(hits[0].coverage, 20.0)

        runner = BlastpRunner("blastp", "makeblastdb")
        matches = runner.hits_to_matches(hits, fam, {"WP_000001.1": prot_short, "WP_000002.1": prot_full})
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].protein_accession, "WP_000002.1")
        self.assertEqual(matches[0].confidence, MatchConfidence.HIGH_CONFIDENCE)
        self.assertIn("qcov=", matches[0].notes)

    def test_hmmer_domtblout_coverage_filter_and_wp_prefix_fallback(self):
        domtbl = (
            "# comment\n"
            "ref|WP_111111.1| - 240 PspA_IM30 PF04012.16 200 1.2e-45 155.0 0.1 1 1 1e-45 1e-45 154.0 0.1 5 185 10 190 8 195 0.98 PspA/IM30 family\n"
            "ref|WP_222222.1| - 400 PspA_IM30 PF04012.16 200 1.0e-12 45.0 0.2 1 1 1e-12 1e-12 44.0 0.2 10 49 100 140 95 145 0.80 partial hit\n"
        )
        hits = parse_hmmer_domtblout(domtbl)
        self.assertEqual(len(hits), 2)
        by_t = {h.target_name: h for h in hits}
        self.assertGreater(by_t["ref|WP_111111.1|"].coverage, 85.0)
        self.assertLess(by_t["ref|WP_222222.1|"].coverage, 30.0)

        fam = ProteinFamily(id=1, project_id=1, name="PspA/IM30", evalue_threshold=1e-5)
        p1 = Protein(id=1, project_id=1, assembly_id=1, protein_accession="WP_111111.1", wp_accession="WP_111111.1", protein_name="hypothetical protein", length=240, is_hypothetical=True)
        p2 = Protein(id=2, project_id=1, assembly_id=1, protein_accession="WP_222222.1", wp_accession="WP_222222.1", protein_name="hypothetical protein", length=400, is_hypothetical=True)

        runner = HmmerRunner("wsl:/usr/bin/hmmsearch", min_coverage=50.0)
        matches = runner.hits_to_matches(hits, fam, {"WP_111111.1": p1, "WP_222222.1": p2})
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].protein_accession, "WP_111111.1")
        self.assertEqual(matches[0].confidence, MatchConfidence.HIGH_CONFIDENCE)
        self.assertGreater(matches[0].coverage, 85.0)

    def test_protein_search_six_layer_false_positive_guard(self):
        pdict = ProteinDictionary()

        # 1. spa dictionary hygiene: "phage shock protein A" must NOT match spa
        spa_fam = ProteinFamily(id=1, project_id=1, name="spa", synonyms=pdict.get_synonyms("spa"))
        prots_spa = [
            Protein(id=1, project_id=1, assembly_id=1, protein_accession="WP_01.1", protein_name="phage shock protein A", description="phage shock protein A [locus_tag=SPA_0123]", length=230),
            Protein(id=2, project_id=1, assembly_id=1, protein_accession="WP_02.1", protein_name="hypothetical protein", description="hypothetical protein [strain SPA-1] [locus_tag=SPA_0456]", length=180),
            Protein(id=3, project_id=1, assembly_id=1, protein_accession="WP_03.1", protein_name="immunoglobulin G-binding protein A", gene_name="spa", length=510),
        ]
        spa_hits = search_proteins_by_annotation(prots_spa, spa_fam)
        self.assertEqual([m.protein_accession for m in spa_hits], ["WP_03.1"])
        self.assertIn("Exact gene match", spa_hits[0].notes)

        # 2. Modifier guard & exclude terms for PspA/IM30
        im30_fam = ProteinFamily(id=2, project_id=1, name="PspA/IM30", synonyms=pdict.get_synonyms("PspA/IM30"))
        prots_im30 = [
            Protein(id=10, project_id=1, assembly_id=1, protein_accession="WP_10.1", protein_name="PspA/IM30 family protein", length=232),
            Protein(id=11, project_id=1, assembly_id=1, protein_accession="WP_11.1", protein_name="PspA transcriptional regulator", length=190),
            Protein(id=12, project_id=1, assembly_id=1, protein_accession="WP_12.1", protein_name="anti-PspA protein", length=120),
            Protein(id=13, project_id=1, assembly_id=1, protein_accession="WP_13.1", protein_name="pneumococcal surface protein A", length=620),
        ]
        im30_hits = search_proteins_by_annotation(prots_im30, im30_fam, organism_name="Anoxybacillus flavithermus")
        self.assertEqual([m.protein_accession for m in im30_hits], ["WP_10.1"])

        # 3. Organism-aware homonym resolution for plain "PspA"
        pspa_fam = ProteinFamily(id=3, project_id=1, name="PspA", synonyms=pdict.get_synonyms("PspA"))
        bacillus_hits = search_proteins_by_annotation(prots_im30, pspa_fam, organism_name="Anoxybacillus flavithermus")
        self.assertEqual([m.protein_accession for m in bacillus_hits], ["WP_10.1"])
        self.assertIn("Non-Streptococcus", bacillus_hits[0].notes)

        strep_hits = search_proteins_by_annotation(prots_im30, pspa_fam, organism_name="Streptococcus pneumoniae TIGR4")
        self.assertEqual([m.protein_accession for m in strep_hits], ["WP_13.1"])
        self.assertIn("Streptococcus context", strep_hits[0].notes)

        # 4. Cohort length outlier flagging
        cohort = [
            ProteinMatch(project_id=1, assembly_id=1, family_id=2, family_name="PspA/IM30", protein_accession="WP_A.1", protein_length=230, match_method=MatchMethod.ANNOTATION, confidence=MatchConfidence.ANNOTATION_ONLY, notes="ok"),
            ProteinMatch(project_id=1, assembly_id=2, family_id=2, family_name="PspA/IM30", protein_accession="WP_B.1", protein_length=235, match_method=MatchMethod.ANNOTATION, confidence=MatchConfidence.ANNOTATION_ONLY, notes="ok"),
            ProteinMatch(project_id=1, assembly_id=3, family_id=2, family_name="PspA/IM30", protein_accession="WP_C.1", protein_length=240, match_method=MatchMethod.ANNOTATION, confidence=MatchConfidence.ANNOTATION_ONLY, notes="ok"),
            ProteinMatch(project_id=1, assembly_id=4, family_id=2, family_name="PspA/IM30", protein_accession="WP_OUT.1", protein_length=48, match_method=MatchMethod.ANNOTATION, confidence=MatchConfidence.ANNOTATION_ONLY, notes="ok"),
        ]
        flag_length_outliers(cohort)
        self.assertNotIn("Length Outlier", cohort[0].notes)
        self.assertIn("Length Outlier", cohort[3].notes)

    def test_qss_zero_shift_tab_weights(self):
        from app.bootstrap import load_stylesheet
        for theme in ("dark", "light"):
            qss = load_stylesheet(theme)
            self.assertIn("QTabWidget::tab-bar", qss)
            self.assertIn("qproperty-drawBase: 0;", qss)
            # Active tab & active nav button must NOT bump font-weight to 700 (prevents horizontal text shift)
            nav_active_idx = qss.index("QPushButton.TopNavBtnActive {")
            nav_active_block = qss[nav_active_idx:qss.index("}", nav_active_idx)]
            self.assertIn("font-weight: 600;", nav_active_block)
            tab_sel_idx = qss.index("QTabBar::tab:selected {")
            tab_sel_block = qss[tab_sel_idx:qss.index("}", tab_sel_idx)]
            self.assertIn("font-weight: 600;", tab_sel_block)

    def test_ncbi_batch_pagination_fetches_all_26_accessions(self):
        from unittest.mock import MagicMock
        eng = NCBIAPIEngine(api_key_getter=lambda: "", email_getter=lambda: "test@example.org")
        accs = [f"GCA_{i:09d}.1" for i in range(1, 27)]

        page1 = {
            "reports": [{"accession": a, "organism": {"organism_name": f"Org {i}"}} for i, a in enumerate(accs[:20], 1)],
            "next_page_token": "TOKEN_PAGE_2",
        }
        page2 = {
            "reports": [{"accession": a, "organism": {"organism_name": f"Org {i}"}} for i, a in enumerate(accs[20:], 21)],
        }
        calls = []

        def fake_post(url, payload):
            calls.append(dict(payload))
            if payload.get("page_token") == "TOKEN_PAGE_2":
                return page2
            return page1

        eng._post_json = MagicMock(side_effect=fake_post)
        res = eng.search_assemblies_batch(accs)
        self.assertEqual(len(res), 26)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].get("page_size"), 100)
        self.assertEqual(calls[1].get("page_token"), "TOKEN_PAGE_2")

    def test_table_builder_and_heatmap_az_sorting_and_all_db_listing(self):
        from app.reporting.table_builder import TableBuilderConfig, build_custom_table
        from app.reporting.visualizer import build_heatmap_data
        with tempfile.TemporaryDirectory() as td:
            ctx = ApplicationContext(config_dir=Path(td))
            try:
                proj = ctx.project_service.create_project("Sort & All DB Test", "")
                _, a_z = ctx.organism_service.register_organism_with_assembly(
                    proj.id, "GCA_000000001.1",
                    {"primary_accession": "GCA_000000001.1", "db_source": "GenBank", "organism_name": "Zymomonas mobilis"},
                    db_source="GenBank",
                )
                _, a_a = ctx.organism_service.register_organism_with_assembly(
                    proj.id, "GCF_000000002.1",
                    {"primary_accession": "GCF_000000002.1", "db_source": "RefSeq", "organism_name": "Anoxybacillus flavithermus"},
                    db_source="RefSeq",
                )
                _, a_g = ctx.organism_service.register_organism_with_assembly(
                    proj.id, "GCA_000000003.1",
                    {"primary_accession": "GCA_000000003.1", "db_source": "GenBank", "organism_name": "Geobacillus kaustophilus"},
                    db_source="GenBank",
                )

                all_asms = ctx.repo.list_assemblies(proj.id, db_source="ALL")
                self.assertEqual(len(all_asms), 3)

                cfg_az = TableBuilderConfig(assembly_ids=[a_z.id, a_a.id, a_g.id], sort_order="organism_asc")
                _, headers, rows = build_custom_table(ctx.repo, proj.id, cfg_az)
                org_idx = headers.index("Organism")
                self.assertEqual(
                    [r[org_idx] for r in rows],
                    ["Anoxybacillus flavithermus", "Geobacillus kaustophilus", "Zymomonas mobilis"],
                )

                cfg_za = TableBuilderConfig(assembly_ids=[a_z.id, a_a.id, a_g.id], sort_order="organism_desc")
                _, headers, rows_za = build_custom_table(ctx.repo, proj.id, cfg_za)
                self.assertEqual(
                    [r[org_idx] for r in rows_za],
                    ["Zymomonas mobilis", "Geobacillus kaustophilus", "Anoxybacillus flavithermus"],
                )

                cfg_acc = TableBuilderConfig(assembly_ids=[a_z.id, a_a.id, a_g.id], sort_order="accession_asc")
                _, headers, rows_acc = build_custom_table(ctx.repo, proj.id, cfg_acc)
                id_idx = headers.index("NCBI_ID")
                self.assertEqual(
                    [r[id_idx] for r in rows_acc],
                    ["GCA_000000001.1", "GCA_000000003.1", "GCF_000000002.1"],
                )

                hm = build_heatmap_data(ctx.repo, proj.id, [a_z.id, a_a.id, a_g.id], [], sort_order="organism_asc")
                self.assertEqual(hm.organisms, ["Anoxybacillus flavithermus", "Geobacillus kaustophilus", "Zymomonas mobilis"])
            finally:
                ctx.shutdown()

    def test_bulk_delete_assemblies_fast_and_cleans_orphans(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = ApplicationContext(config_dir=Path(td))
            try:
                proj = ctx.project_service.create_project("Bulk Remove Perf", "")
                asm_ids = []
                for g in range(10):
                    _, asm = ctx.organism_service.register_organism_with_assembly(
                        proj.id,
                        f"Strain_{g}",
                        {"primary_accession": f"GCA_{g:09d}.1", "db_source": "GenBank", "organism_name": f"Bacillus sp. {g}"},
                        db_source="GenBank",
                    )
                    asm_ids.append(asm.id)
                    prots = [
                        Protein(
                            project_id=proj.id,
                            assembly_id=asm.id,
                            protein_accession=f"WP_{g:03d}{p:05d}.1",
                            wp_accession=f"WP_{g:03d}{p:05d}.1",
                            protein_name=f"protein {p}",
                            length=220,
                        )
                        for p in range(1000)
                    ]
                    ctx.repo.bulk_upsert_proteins(prots)

                t0 = time.monotonic()
                removed = ctx.repo.delete_assemblies(asm_ids)
                elapsed = time.monotonic() - t0
                self.assertEqual(removed, 10)
                self.assertLess(elapsed, 3.0)
                self.assertEqual(len(ctx.repo.list_assemblies(proj.id)), 0)
                self.assertEqual(len(ctx.repo.list_organisms(proj.id)), 0)
                self.assertEqual(len(ctx.repo.list_proteins(proj.id)), 0)
            finally:
                ctx.shutdown()
