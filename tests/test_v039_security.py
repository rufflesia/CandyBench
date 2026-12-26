from __future__ import annotations

import csv
import gzip
import logging
import sqlite3
import ssl
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import openpyxl

from app.analysis.fasta_parser import iter_fasta_records
from app.analysis.hmm import HmmerRunner
from app.analysis.query_parser import parse_datasets_dsl, parse_multisearch_input
from app.core.application import ApplicationContext
from app.core.config import SecretStore
from app.infrastructure.downloads.download_manager import ResumableDownloader
from app.infrastructure.filesystem.shell_open import reveal_in_file_manager
from app.infrastructure.logging.logger import register_secret_for_redaction
from app.infrastructure.ncbi.api_engine import NCBIAPIEngine
from app.infrastructure.ncbi.cli_engine import NCBIDatasetsCLIEngine
from app.infrastructure.security.crypto import (
    CryptoError,
    FIELD_PREFIX,
    WorkspaceCipher,
    decrypt_bytes_with_key,
    decrypt_file_with_password,
    encrypt_bytes_with_key,
    encrypt_file_with_password,
    generate_master_key,
    secure_zero_bytearray,
)
from app.infrastructure.security.guards import (
    BoundedTextReader,
    BufferLimitError,
    SecurityViolationError,
    safe_extract_zip_members,
    sanitize_spreadsheet_cell,
    validate_accession_token,
    validate_sql_identifier,
)
from app.infrastructure.security.network_guard import (
    ALLOWED_NCBI_DOMAINS,
    create_strict_ssl_context,
    redact_secrets,
    safe_request,
    validate_github_release_url,
    validate_https_url,
)
from app.infrastructure.updates.update_checker import check_latest_github_release
from app.reporting.table_builder import export_custom_table_csv, export_custom_table_excel


class _FakeHTTPResponse:
    def __init__(self, status_code: int, headers: dict, chunks: list[bytes]) -> None:
        self.status_code = status_code
        self.headers = headers
        self._chunks = chunks
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True

    def close(self) -> None:
        self.closed = True

    def iter_content(self, chunk_size: int = 65536):
        for c in self._chunks:
            yield c

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class TestV039Security(unittest.TestCase):
    def test_aes_gcm_encryption_tamper_detection_and_memory_zeroization(self):
        key = generate_master_key()
        plaintext = b"Sensitive cohort genome metadata & analysis notes"
        blob = encrypt_bytes_with_key(plaintext, key, aad=b"ctx:1")
        self.assertEqual(decrypt_bytes_with_key(blob, key, aad=b"ctx:1"), plaintext)

        with self.assertRaises(CryptoError):
            decrypt_bytes_with_key(blob, key, aad=b"ctx:wrong")

        tampered = bytearray(blob)
        tampered[-1] ^= 0xFF
        with self.assertRaises(CryptoError):
            decrypt_bytes_with_key(bytes(tampered), key, aad=b"ctx:1")

        wrong_key = generate_master_key()
        with self.assertRaises(CryptoError):
            decrypt_bytes_with_key(blob, wrong_key, aad=b"ctx:1")

        secret_buf = bytearray(b"SUPER_SECRET_KEY_MATERIAL_32BYTE")
        secure_zero_bytearray(secret_buf)
        self.assertEqual(bytes(secret_buf), b"\x00" * len(secret_buf))

        cipher = WorkspaceCipher(key, enabled=True)
        enc_txt = cipher.encrypt_text("Private note", context="projects.description")
        self.assertTrue(enc_txt.startswith(FIELD_PREFIX))
        self.assertNotIn("Private note", enc_txt)
        self.assertEqual(cipher.decrypt_text(enc_txt, context="projects.description"), "Private note")
        cipher.close()
        self.assertFalse(cipher.enabled)

    def test_encrypted_file_backup_and_export_roundtrip_and_tamper_block(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "sample.bin"
            enc = Path(td) / "sample.bin.cbenc"
            dec = Path(td) / "sample_dec.bin"
            payload = b">WP_000018290.1 rpoB\nMVYSYTEKKRIRKDFGKRPQVLDVPYLLSIQ\n" * 40
            src.write_bytes(payload)

            encrypt_file_with_password(src, enc, "StrongPass#2026")
            self.assertNotIn(b"WP_000018290", enc.read_bytes())

            decrypt_file_with_password(enc, dec, "StrongPass#2026")
            self.assertEqual(dec.read_bytes(), payload)

            with self.assertRaises(CryptoError):
                decrypt_file_with_password(enc, dec, "WrongPass#2026")

            corrupted = bytearray(enc.read_bytes())
            corrupted[-5] ^= 0x55
            enc.write_bytes(bytes(corrupted))
            with self.assertRaises(CryptoError):
                decrypt_file_with_password(enc, dec, "StrongPass#2026")

    def test_workspace_sqlite_encrypted_at_rest_and_encrypted_export(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = ApplicationContext(config_dir=Path(td))
            try:
                secret_note = "Confidential cohort notes XYZ-9988"
                proj = ctx.project_service.create_project("Encrypted Study", secret_note)
                ctx.repo.set_cached_query("k_secret", {"note": "cached_secret_value"}, ttl_seconds=600)

                conn = sqlite3.connect(str(ctx.repo.db_path))
                try:
                    raw_desc = conn.execute("SELECT description FROM projects WHERE id=?", (proj.id,)).fetchone()[0]
                    raw_cache = conn.execute("SELECT payload_json FROM query_cache WHERE cache_key=?", ("k_secret",)).fetchone()[0]
                finally:
                    conn.close()

                self.assertTrue(raw_desc.startswith(FIELD_PREFIX))
                self.assertNotIn("Confidential", raw_desc)
                self.assertTrue(raw_cache.startswith(FIELD_PREFIX))
                self.assertNotIn("cached_secret_value", raw_cache)

                loaded_proj = ctx.repo.get_project(proj.id)
                self.assertEqual(loaded_proj.description, secret_note)
                self.assertEqual(ctx.repo.get_cached_query("k_secret"), {"note": "cached_secret_value"})

                enc_bak = ctx.project_service.backup_database_encrypted("BackupPass#99")
                self.assertTrue(enc_bak.is_file())
                self.assertTrue(enc_bak.name.endswith(".sqlite3.cbenc"))
                restored_db = Path(td) / "restored.sqlite3"
                ctx.project_service.decrypt_database_backup(enc_bak, restored_db, "BackupPass#99")
                self.assertTrue(restored_db.read_bytes().startswith(b"SQLite format 3\x00"))

                _, asm = ctx.organism_service.register_organism_with_assembly(
                    proj.id,
                    "E. coli",
                    {"primary_accession": "GCF_000005845.2", "db_source": "RefSeq", "organism_name": "Escherichia coli"},
                    db_source="RefSeq",
                )
                asm_dir = Path(ctx.config.downloads_dir) / f"project_{proj.id}" / "GCF_000005845.2"
                asm_dir.mkdir(parents=True, exist_ok=True)
                (asm_dir / "protein.faa").write_text(">WP_000018290.1 rpoB\nMVYSYTEKKR\n", encoding="utf-8")
                ctx.repo.update_assembly_status(asm.id, local_dir=str(asm_dir))

                out = ctx.export_service.export_project_files(
                    proj.id,
                    [asm.id],
                    Path(td) / "out_enc",
                    as_zip=True,
                    encrypt_password="ExportPass#77",
                )
                enc_zip = Path(out.output_path)
                self.assertTrue(enc_zip.name.endswith(".zip.cbenc"))
                self.assertFalse(enc_zip.read_bytes().startswith(b"PK"))

                dec_zip = Path(td) / "dec_export.zip"
                decrypt_file_with_password(enc_zip, dec_zip, "ExportPass#77")
                with zipfile.ZipFile(dec_zip, "r") as zf:
                    self.assertIn("analysis_manifest.json", zf.namelist())
            finally:
                ctx.shutdown()

    def test_secret_store_never_writes_plaintext_api_key(self):
        with tempfile.TemporaryDirectory() as td:
            store = SecretStore(Path(td))
            with patch.dict("sys.modules", {"keyring": None}):
                store.set_secret("ncbi_api_key", "MY_SUPER_PRIVATE_NCBI_KEY_999")
                raw_json = (Path(td) / ".secrets.json").read_text(encoding="utf-8")
                self.assertNotIn("MY_SUPER_PRIVATE_NCBI_KEY_999", raw_json)
                self.assertNotIn("b64:", raw_json)
                self.assertEqual(store.get_secret("ncbi_api_key"), "MY_SUPER_PRIVATE_NCBI_KEY_999")

    def test_zip_bomb_symlink_and_path_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "out"

            trav_zip = Path(td) / "trav.zip"
            with zipfile.ZipFile(trav_zip, "w") as zf:
                zf.writestr("../../evil.txt", b"escape")
            with zipfile.ZipFile(trav_zip, "r") as zf:
                with self.assertRaises(SecurityViolationError):
                    safe_extract_zip_members(zf, dest, flatten=False)

            sym_zip = Path(td) / "sym.zip"
            with zipfile.ZipFile(sym_zip, "w") as zf:
                zi = zipfile.ZipInfo("link.txt")
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, "/etc/passwd")
            with zipfile.ZipFile(sym_zip, "r") as zf:
                with self.assertRaises(SecurityViolationError):
                    safe_extract_zip_members(zf, dest, flatten=False)

            bomb_zip = Path(td) / "bomb.zip"
            with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("zeros.txt", b"A" * (3 * 1024 * 1024))
            with zipfile.ZipFile(bomb_zip, "r") as zf:
                with self.assertRaises(BufferLimitError):
                    safe_extract_zip_members(zf, dest, flatten=True, max_ratio=50.0)
                with self.assertRaises(BufferLimitError):
                    safe_extract_zip_members(zf, dest, flatten=True, max_single_file_bytes=512 * 1024)

    def test_gzip_bomb_fasta_and_parser_buffer_limits(self):
        with tempfile.TemporaryDirectory() as td:
            gz_path = Path(td) / "bomb.faa.gz"
            with gzip.open(gz_path, "wt", encoding="utf-8") as gz:
                gz.write(">WP_000001.1 test\n")
                gz.write(("A" * 1000 + "\n") * 200)

            with self.assertRaises(BufferLimitError):
                with BoundedTextReader(gz_path, max_bytes=32 * 1024) as reader:
                    for _ in reader:
                        pass

            with self.assertRaises(BufferLimitError):
                list(iter_fasta_records(gz_path, max_bytes=32 * 1024))

            long_line = Path(td) / "longline.faa"
            long_line.write_text(">h\n" + ("M" * 4096) + "\n", encoding="utf-8")
            with self.assertRaises(BufferLimitError):
                with BoundedTextReader(long_line, max_line_chars=1024) as reader:
                    for _ in reader:
                        pass

            with self.assertRaises(BufferLimitError):
                parse_multisearch_input("GCA_000000001.1\n" * 5005)
            with self.assertRaises(BufferLimitError):
                parse_datasets_dsl("summary genome taxon " + ("A" * 5000))

    def test_network_ssrf_tls_redirect_and_response_buffer_guards(self):
        ctx = create_strict_ssl_context()
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        if hasattr(ssl, "TLSVersion"):
            self.assertGreaterEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)

        for bad_url in [
            "http://api.ncbi.nlm.nih.gov/datasets/v2/genome",
            "https://127.0.0.1/admin",
            "https://localhost/secret",
            "https://169.254.169.254/latest/meta-data/",
            "https://10.0.0.5/internal",
            "https://user:pass@api.ncbi.nlm.nih.gov/datasets/v2",
            "https://evil.example.com/datasets/v2",
            "https://api.ncbi.nlm.nih.gov/datasets\r\nX-Injected: 1",
        ]:
            with self.assertRaises(SecurityViolationError, msg=f"Should block: {bad_url}"):
                validate_https_url(bad_url, allowed_domains=ALLOWED_NCBI_DOMAINS)

        self.assertEqual(
            validate_https_url("https://api.ncbi.nlm.nih.gov/datasets/v2", allowed_domains=ALLOWED_NCBI_DOMAINS),
            "https://api.ncbi.nlm.nih.gov/datasets/v2",
        )
        self.assertEqual(
            validate_github_release_url("https://github.com/rufflesia/CandyBench/releases/tag/v0.3.9", "rufflesia/CandyBench"),
            "https://github.com/rufflesia/CandyBench/releases/tag/v0.3.9",
        )
        with self.assertRaises(SecurityViolationError):
            validate_github_release_url("https://evil.example.com/phish", "rufflesia/CandyBench")

        mock_sess = MagicMock()
        mock_sess.request.return_value = _FakeHTTPResponse(
            302,
            {"Location": "https://127.0.0.1/steal"},
            [],
        )
        with self.assertRaises(SecurityViolationError):
            safe_request(mock_sess, "GET", "https://api.ncbi.nlm.nih.gov/datasets/v2/test", allowed_domains=ALLOWED_NCBI_DOMAINS)

        mock_sess_big = MagicMock()
        mock_sess_big.request.return_value = _FakeHTTPResponse(
            200,
            {"Content-Length": "999999999"},
            [b"x" * 1024],
        )
        with self.assertRaises(BufferLimitError):
            safe_request(
                mock_sess_big,
                "GET",
                "https://api.ncbi.nlm.nih.gov/datasets/v2/test",
                allowed_domains=ALLOWED_NCBI_DOMAINS,
                max_bytes=1024 * 1024,
            )

        mock_dl_sess = MagicMock()
        mock_dl_sess.get.return_value = _FakeHTTPResponse(
            200,
            {"Content-Length": "50000"},
            [b"B" * 20000, b"B" * 20000],
        )
        dl = ResumableDownloader(session=mock_dl_sess, max_retries=0, allowed_domains=ALLOWED_NCBI_DOMAINS)
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(BufferLimitError):
                dl.download_file(
                    "https://api.ncbi.nlm.nih.gov/datasets/v2/genome/accession/GCF_000005845.2/download",
                    Path(td) / "out.zip",
                    max_bytes=10000,
                )

    def test_update_checker_sanitizes_malicious_html_url_and_blocks_bad_repo(self):
        with self.assertRaises(SecurityViolationError):
            check_latest_github_release("0.3.9", repo="../evil/repo")

        with patch("app.infrastructure.updates.update_checker._fetch_release_json") as mock_fetch:
            mock_fetch.return_value = {
                "tag_name": "v9.9.9",
                "html_url": "https://evil.example.com/malware.exe",
                "name": "Fake",
            }
            info = check_latest_github_release("0.3.9", repo="rufflesia/CandyBench")
            self.assertIsNotNone(info)
            self.assertEqual(info.release_url, "https://github.com/rufflesia/CandyBench/releases/latest")

    def test_injection_defenses_sql_accession_cli_wsl_shell_and_spreadsheet(self):
        self.assertEqual(validate_sql_identifier("assemblies"), "assemblies")
        for bad_sql in ["assemblies; DROP TABLE projects", "1bad", "col--", "a b"]:
            with self.assertRaises(SecurityViolationError):
                validate_sql_identifier(bad_sql)

        self.assertEqual(validate_accession_token("GCF_000005845.2"), "GCF_000005845.2")
        for bad_acc in ["../../etc/passwd", "--flag", "GCF_1/../../evil", "GCF_1;rm -rf /"]:
            with self.assertRaises(SecurityViolationError):
                validate_accession_token(bad_acc)

        eng = NCBIAPIEngine(api_key_getter=lambda: "SECRET_KEY_123456", email_getter=lambda: "a@b.org")
        with self.assertRaises(SecurityViolationError):
            eng.get_download_summary("../evil")

        with patch("app.infrastructure.ncbi.cli_engine.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="{}", stderr="")
            cli = NCBIDatasetsCLIEngine(lambda: "/usr/bin/datasets", lambda: "CLI_SECRET_987654")
            cli.download_metadata("GCF_000005845.2")
            args_called = mock_run.call_args.args[0]
            env_called = mock_run.call_args.kwargs["env"]
            self.assertNotIn("CLI_SECRET_987654", " ".join(args_called))
            self.assertNotIn("--api-key", args_called)
            self.assertEqual(env_called.get("NCBI_API_KEY"), "CLI_SECRET_987654")

        bad_runner = HmmerRunner("wsl:hmmsearch;whoami")
        with self.assertRaises(SecurityViolationError):
            bad_runner.build_command(Path("a.out"), 1e-5, Path("b.hmm"), Path("c.faa"))

        self.assertFalse(reveal_in_file_manager("-malicious-flag"))
        self.assertFalse(reveal_in_file_manager("foo\x00bar"))

        self.assertEqual(sanitize_spreadsheet_cell("=CMD|' /C calc'!A0"), "'=CMD|' /C calc'!A0")
        self.assertEqual(sanitize_spreadsheet_cell("@SUM(1+1)"), "'@SUM(1+1)")
        self.assertEqual(sanitize_spreadsheet_cell("+cmd|'/C calc'!A0"), "'+cmd|'/C calc'!A0")
        self.assertEqual(sanitize_spreadsheet_cell("+"), "+")
        self.assertEqual(sanitize_spreadsheet_cell("-"), "-")
        self.assertEqual(sanitize_spreadsheet_cell("-1.25e-10"), "-1.25e-10")

        with tempfile.TemporaryDirectory() as td:
            csv_out = Path(td) / "safe.csv"
            xlsx_out = Path(td) / "safe.xlsx"
            export_custom_table_csv(["Organism", "Orientation"], [['=HYPERLINK("http://evil")', "-"]], csv_out)
            with open(csv_out, "r", encoding="utf-8-sig") as fh:
                rows = list(csv.reader(fh))
            self.assertTrue(rows[1][0].startswith("'="))
            self.assertEqual(rows[1][1], "-")

            export_custom_table_excel(["Organism", "Orientation"], [["=1+1", "+"]], xlsx_out)
            wb = openpyxl.load_workbook(xlsx_out)
            ws = wb.active
            self.assertEqual(ws.cell(row=2, column=1).value, "'=1+1")
            self.assertEqual(ws.cell(row=2, column=2).value, "+")

    def test_secret_redaction_in_logs_and_db_errors(self):
        fake_key = "NCBI_LIVE_SECRET_ABC987654321"
        register_secret_for_redaction(fake_key)
        sample = f"GET https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?api_key={fake_key}&db=protein"
        red = redact_secrets(sample, extra_secrets=[fake_key])
        self.assertNotIn(fake_key, red)
        self.assertIn("[REDACTED]", red)

        with tempfile.TemporaryDirectory() as td:
            ctx = ApplicationContext(config_dir=Path(td))
            try:
                ctx.config_manager.set_ncbi_api_key(fake_key)
                ctx.repo.log_error("api", f"Failed request with api_key={fake_key} and raw {fake_key}")
                errs = ctx.repo.list_errors()
                self.assertEqual(len(errs), 1)
                err_msg = errs[0]["message"] if isinstance(errs[0], dict) else errs[0].message
                self.assertNotIn(fake_key, err_msg)
                self.assertIn("[REDACTED]", err_msg)

                log_file = Path(ctx.config.logs_dir) / "candybench.log"
                ctx.logger.error("Leaked test token %s and --api-key %s", fake_key, fake_key)
                for h in logging.getLogger("bge").handlers:
                    h.flush()
                log_text = log_file.read_text(encoding="utf-8")
                self.assertNotIn(fake_key, log_text)
            finally:
                ctx.shutdown()
