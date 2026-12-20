from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.analysis.blast import BlastpRunner
from app.analysis.domain_analysis import synthesize_evidence
from app.analysis.fasta_parser import parse_protein_fasta
from app.analysis.file_inspector import parse_gff3_protein_map
from app.analysis.hmm import HmmerRunner
from app.analysis.protein_search import flag_length_outliers, search_proteins_by_annotation
from app.core.task_manager import TaskHandle
from app.domain.models.entities import (
    AnalysisRun, AnalysisStatus, Assembly, DownloadJob, DownloadStatus,
    MatchConfidence, MatchMethod, ProteinMatch, utc_now_iso,
)
from app.infrastructure.database.repository import DatabaseRepository
from app.infrastructure.downloads.download_manager import DownloadProgress, format_size, format_speed
from app.infrastructure.filesystem.atomic_io import compute_sha256
from app.infrastructure.logging.logger import get_logger
from app.infrastructure.ncbi.manager import NCBIManager
from app.infrastructure.tools.component_manager import ComponentManager

logger = get_logger("services.workflow")


class _BatchProgressTracker:
    def __init__(
        self,
        total_items: int,
        on_progress: Optional[Callable[[float, str], None]],
    ) -> None:
        self.total_items = max(1, total_items)
        self.on_progress = on_progress
        self._lock = threading.Lock()
        self._item_pct: Dict[str, float] = {}
        self._item_done: Dict[str, int] = {}
        self._item_total: Dict[str, int] = {}
        self._item_speed: Dict[str, float] = {}
        self._completed = 0

    def update_item(self, key: str, dp: DownloadProgress) -> None:
        if not self.on_progress:
            return
        with self._lock:
            self._item_pct[key] = max(0.0, min(100.0, dp.percent))
            self._item_done[key] = dp.downloaded_bytes
            self._item_total[key] = dp.total_bytes
            self._item_speed[key] = dp.speed_bps
            pct, msg = self._build_summary(active_label=key)
        self.on_progress(pct, msg)

    def mark_finished(self, key: str, label: str = "") -> None:
        if not self.on_progress:
            return
        with self._lock:
            self._completed += 1
            self._item_pct[key] = 100.0
            self._item_speed[key] = 0.0
            if self._item_total.get(key, 0) > 0:
                self._item_done[key] = self._item_total[key]
            pct, msg = self._build_summary(active_label=label or key)
        self.on_progress(pct, msg)

    def _build_summary(self, active_label: str) -> tuple[float, str]:
        pct = min(100.0, sum(self._item_pct.values()) / self.total_items)
        done_b = sum(self._item_done.values())
        tot_b = sum(self._item_total.values())
        spd = sum(self._item_speed.values())
        spd_txt = format_speed(spd)
        spd_part = f" · {spd_txt}" if spd_txt else ""
        if tot_b > 0:
            rem_b = max(0, tot_b - done_b)
            msg = (
                f"{self._completed}/{self.total_items} · {active_label} · "
                f"{format_size(done_b)} / {format_size(tot_b)} ({format_size(rem_b)} remaining{spd_part})"
            )
        elif done_b > 0:
            msg = f"{self._completed}/{self.total_items} · {active_label} · {format_size(done_b)}{spd_part}"
        else:
            msg = f"{self._completed}/{self.total_items} · {active_label}"
        return pct, msg


class WorkflowService:
    def __init__(
        self,
        repo: DatabaseRepository,
        ncbi: NCBIManager,
        component_manager: ComponentManager,
        downloads_dir: Path,
        max_workers_getter: Optional[Callable[[], int]] = None,
        hmmer_min_coverage_getter: Optional[Callable[[], float]] = None,
    ) -> None:
        self.repo = repo
        self.ncbi = ncbi
        self.component_manager = component_manager
        self.downloads_dir = Path(downloads_dir)
        self._get_max_workers = max_workers_getter or (lambda: 3)
        self._get_hmmer_min_coverage = hmmer_min_coverage_getter or (lambda: 50.0)

    def _worker_count(self, requested: Optional[int], item_count: int) -> int:
        base = requested if requested is not None else self._get_max_workers()
        return max(1, min(6, int(base), max(1, item_count)))

    def _preferred_protein_accessions(self, asm: Assembly) -> List[str]:
        ordered: List[str] = []
        for acc in (asm.refseq_accession, asm.primary_accession, asm.genbank_accession):
            if acc and acc.strip() and acc.strip() not in ordered:
                ordered.append(acc.strip())
        return ordered

    def ensure_assembly_proteins(
        self,
        project_id: int,
        asm: Assembly,
        task_handle: Optional[TaskHandle] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_transfer: Optional[Callable[[DownloadProgress], None]] = None,
    ) -> int:
        assert asm.id is not None
        existing = self.repo.list_proteins(project_id, assembly_id=asm.id)
        if existing:
            return len(existing)

        dest_dir = Path(asm.local_dir) if asm.local_dir else (self.downloads_dir / f"project_{project_id}" / asm.primary_accession)
        local_faa = self._find_local_protein_fasta(dest_dir)
        if local_faa:
            if on_status:
                on_status(f"Indexing local proteins for {asm.primary_accession}...")
            return self.ingest_protein_fasta(project_id, asm, local_faa)

        dest_dir.mkdir(parents=True, exist_ok=True)
        candidates = self._preferred_protein_accessions(asm)
        last_err: Optional[Exception] = None

        for acc in candidates:
            if on_status:
                on_status(f"Downloading protein FASTA for {acc}...")
            job = DownloadJob(
                project_id=project_id,
                assembly_id=asm.id,
                accession=acc,
                asset_type="protein_fasta",
                category="genome",
                destination_path=str(dest_dir),
                relative_path=f"downloads/project_{project_id}/{asm.primary_accession}",
                status=DownloadStatus.DOWNLOADING,
            )
            self.repo.upsert_download_job(job)
            self.repo.update_assembly_status(asm.id, download_status=DownloadStatus.DOWNLOADING)

            def _prog(dp: DownloadProgress, label=acc):
                if on_transfer:
                    on_transfer(dp)
                if on_status:
                    on_status(dp.format_summary(label))

            try:
                prot_file, engine_used = self.ncbi.download_proteins(
                    acc, dest_dir, task_handle=task_handle, on_progress=_prog
                )
                checksum = compute_sha256(prot_file)
                job.engine_used = engine_used
                job.status = DownloadStatus.COMPLETED
                job.checksum_actual = checksum
                job.destination_path = str(prot_file)
                job.total_bytes = prot_file.stat().st_size if prot_file.exists() else 0
                job.downloaded_bytes = job.total_bytes
                job.error_message = None
                self.repo.upsert_download_job(job)
                self.repo.update_assembly_status(
                    asm.id, download_status=DownloadStatus.COMPLETED, local_dir=str(dest_dir)
                )
                count = self.ingest_protein_fasta(project_id, asm, prot_file)
                if count > 0:
                    return count
                last_err = FileNotFoundError(f"Downloaded protein FASTA for {acc} was empty.")
            except Exception as exc:
                last_err = exc
                logger.warning("Protein FASTA download failed for %s (%s); checking fallback accession.", acc, exc)
                job.status = DownloadStatus.FAILED
                job.error_message = str(exc)
                self.repo.upsert_download_job(job)

        self.repo.update_assembly_status(asm.id, download_status=DownloadStatus.FAILED)
        raise FileNotFoundError(
            f"Protein FASTA could not be retrieved for {asm.primary_accession} "
            f"(tried: {', '.join(candidates)}). "
            f"Some unannotated GenBank (GCA_) assemblies have no protein FASTA on NCBI — try selecting a RefSeq (GCF_) assembly. "
            f"Last error: {last_err}"
        )

    def _download_single_assembly(
        self,
        project_id: int,
        asm: Assembly,
        tracker: _BatchProgressTracker,
        task_handle: Optional[TaskHandle] = None,
    ) -> str:
        if task_handle:
            task_handle.wait_if_paused()
            if task_handle.is_cancelled():
                return "cancelled"
        assert asm.id is not None
        dest_dir = self.downloads_dir / f"project_{project_id}" / asm.primary_accession
        dest_dir.mkdir(parents=True, exist_ok=True)
        target_acc = asm.refseq_accession or asm.primary_accession

        job = DownloadJob(
            project_id=project_id,
            assembly_id=asm.id,
            accession=target_acc,
            asset_type="assembly_package",
            category="genome",
            destination_path=str(dest_dir),
            relative_path=f"downloads/project_{project_id}/{asm.primary_accession}",
            status=DownloadStatus.DOWNLOADING,
        )
        self.repo.upsert_download_job(job)
        self.repo.update_assembly_status(asm.id, download_status=DownloadStatus.DOWNLOADING)

        def _dl_prog(dp: DownloadProgress):
            tracker.update_item(target_acc, dp)

        try:
            files, engine_used = self.ncbi.download_assembly(
                target_acc, dest_dir, task_handle=task_handle, on_progress=_dl_prog
            )
            prot_file = files.get("protein_fasta")
            checksum = compute_sha256(prot_file) if (prot_file and prot_file.exists()) else None
            total_sz = sum(p.stat().st_size for p in files.values() if isinstance(p, Path) and p.exists())
            job.engine_used = engine_used
            job.status = DownloadStatus.COMPLETED
            job.checksum_actual = checksum
            job.total_bytes = total_sz
            job.downloaded_bytes = total_sz
            job.error_message = None
            self.repo.upsert_download_job(job)
            self.repo.update_assembly_status(
                asm.id, download_status=DownloadStatus.COMPLETED, local_dir=str(dest_dir)
            )
            if prot_file and prot_file.exists():
                self.ingest_protein_fasta(project_id, asm, prot_file)
            tracker.mark_finished(target_acc, f"Completed {target_acc}")
            return "succeeded"
        except InterruptedError:
            job.status = DownloadStatus.PAUSED
            self.repo.upsert_download_job(job)
            self.repo.update_assembly_status(asm.id, download_status=DownloadStatus.PAUSED)
            return "cancelled"
        except Exception as exc:
            logger.error("Download failed for %s: %s", target_acc, exc)
            job.status = DownloadStatus.FAILED
            job.error_message = str(exc)
            self.repo.upsert_download_job(job)
            self.repo.update_assembly_status(asm.id, download_status=DownloadStatus.FAILED)
            self.repo.log_error(
                stage="download",
                message=f"Genome download failed: {exc}",
                project_id=project_id,
                entity_ref=target_acc,
            )
            tracker.mark_finished(target_acc, f"Failed {target_acc}")
            return "failed"

    def download_project_assemblies(
        self,
        project_id: int,
        assembly_ids: Optional[List[int]] = None,
        incremental: bool = True,
        max_workers: Optional[int] = None,
        task_handle: Optional[TaskHandle] = None,
        on_progress: Optional[Callable[[float, str], None]] = None,
    ) -> Dict[str, int]:
        assemblies = self.repo.list_assemblies(project_id)
        if assembly_ids is not None:
            id_set = set(assembly_ids)
            assemblies = [a for a in assemblies if a.id in id_set]
        if incremental:
            assemblies = [a for a in assemblies if a.download_status != DownloadStatus.COMPLETED]

        total = len(assemblies)
        if total == 0:
            return {"total": 0, "succeeded": 0, "failed": 0}

        tracker = _BatchProgressTracker(total, on_progress)
        workers = self._worker_count(max_workers, total)
        succeeded = 0
        failed = 0

        if workers == 1:
            for asm in assemblies:
                outcome = self._download_single_assembly(project_id, asm, tracker, task_handle)
                if outcome == "succeeded":
                    succeeded += 1
                elif outcome == "failed":
                    failed += 1
                else:
                    break
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [
                    pool.submit(self._download_single_assembly, project_id, asm, tracker, task_handle)
                    for asm in assemblies
                ]
                for fut in as_completed(futures):
                    outcome = fut.result()
                    if outcome == "succeeded":
                        succeeded += 1
                    elif outcome == "failed":
                        failed += 1

        return {"total": total, "succeeded": succeeded, "failed": failed}

    def download_selected_wp_proteins(
        self,
        project_id: int,
        items: List[Dict[str, Optional[str]]],
        include_full_genome: bool = False,
        max_workers: Optional[int] = None,
        task_handle: Optional[TaskHandle] = None,
        on_progress: Optional[Callable[[float, str], None]] = None,
    ) -> Dict[str, Any]:
        deduped: List[Dict[str, Optional[str]]] = []
        seen: set[str] = set()
        for it in items:
            acc = (it.get("wp_accession") or it.get("protein_accession") or "").strip()
            if acc and acc != "ANALYSIS_FAILED" and acc not in seen:
                seen.add(acc)
                deduped.append({
                    "accession": acc,
                    "assembly_accession": (it.get("assembly_accession") or "").strip() or None,
                    "assembly_id": it.get("assembly_id"),
                })

        total = len(deduped)
        if total == 0:
            return {"total": 0, "succeeded": 0, "failed": 0, "saved_dirs": [], "errors": []}

        asset_type = "wp_protein_and_genome" if include_full_genome else "wp_protein_and_gene"
        tracker = _BatchProgressTracker(total, on_progress)
        workers = self._worker_count(max_workers, total)
        saved_dirs: List[str] = []
        errors: List[str] = []
        succeeded = 0
        failed = 0

        def _fetch_one(entry: Dict[str, Optional[str]]) -> tuple[bool, str]:
            if task_handle:
                task_handle.wait_if_paused()
                if task_handle.is_cancelled():
                    return False, "Cancelled"
            acc = entry["accession"] or ""
            pref_asm = entry["assembly_accession"]
            asm_id_val = int(entry["assembly_id"]) if entry.get("assembly_id") else None
            dest_dir = self.downloads_dir / f"project_{project_id}" / "wp_proteins" / acc

            job = DownloadJob(
                project_id=project_id,
                assembly_id=asm_id_val,
                accession=acc,
                asset_type=asset_type,
                category="protein",
                destination_path=str(dest_dir),
                relative_path=f"downloads/project_{project_id}/wp_proteins/{acc}",
                engine_used="api",
                status=DownloadStatus.DOWNLOADING,
            )
            self.repo.upsert_download_job(job)

            try:
                res = self.ncbi.download_wp_protein_package(
                    protein_accession=acc,
                    dest_dir=dest_dir,
                    preferred_assembly=pref_asm,
                    include_full_genome=include_full_genome,
                    task_handle=task_handle,
                )
                prot_file = Path(res["files"]["protein_fasta"])
                total_sz = sum(Path(p).stat().st_size for p in res["files"].values() if Path(p).is_file())
                job.status = DownloadStatus.COMPLETED
                job.checksum_actual = compute_sha256(prot_file) if prot_file.exists() else None
                job.destination_path = str(dest_dir)
                job.total_bytes = total_sz
                job.downloaded_bytes = total_sz
                job.error_message = None
                self.repo.upsert_download_job(job)
                tracker.mark_finished(acc, f"Fetched {acc} ({format_size(total_sz)})")
                return True, str(dest_dir)
            except Exception as exc:
                job.status = DownloadStatus.FAILED
                job.error_message = str(exc)
                self.repo.upsert_download_job(job)
                self.repo.log_error(stage="wp_download", message=str(exc), project_id=project_id, entity_ref=acc)
                tracker.mark_finished(acc, f"Failed {acc}")
                return False, f"{acc}: {exc}"

        if workers == 1:
            for entry in deduped:
                ok, payload = _fetch_one(entry)
                if ok:
                    succeeded += 1
                    saved_dirs.append(payload)
                else:
                    failed += 1
                    errors.append(payload)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_fetch_one, e) for e in deduped]
                for fut in as_completed(futures):
                    ok, payload = fut.result()
                    if ok:
                        succeeded += 1
                        saved_dirs.append(payload)
                    else:
                        failed += 1
                        errors.append(payload)

        return {
            "total": total,
            "succeeded": succeeded,
            "failed": failed,
            "saved_dirs": saved_dirs,
            "errors": errors,
        }

    def download_assembly_formats(
        self,
        project_id: int,
        asm: Assembly,
        include_types: List[str],
        task_handle: Optional[TaskHandle] = None,
        on_progress: Optional[Callable[[float, str], None]] = None,
    ) -> Dict[str, Path]:
        assert asm.id is not None
        dest_dir = Path(asm.local_dir) if asm.local_dir else (self.downloads_dir / f"project_{project_id}" / asm.primary_accession)
        dest_dir.mkdir(parents=True, exist_ok=True)
        target_acc = asm.refseq_accession if asm.db_source == "RefSeq" and asm.refseq_accession else asm.primary_accession

        def _prog(dp: DownloadProgress):
            if on_progress:
                on_progress(dp.percent, dp.format_summary(target_acc))

        files, engine_used = self.ncbi.download_assembly(
            target_acc,
            dest_dir,
            include_types_override=include_types,
            task_handle=task_handle,
            on_progress=_prog,
        )
        total_sz = sum(p.stat().st_size for p in files.values() if isinstance(p, Path) and p.exists())
        self.repo.update_assembly_status(asm.id, download_status=DownloadStatus.COMPLETED, local_dir=str(dest_dir))
        self.repo.upsert_download_job(DownloadJob(
            project_id=project_id,
            assembly_id=asm.id,
            accession=target_acc,
            asset_type=",".join(include_types),
            category="genome",
            destination_path=str(dest_dir),
            relative_path=f"downloads/project_{project_id}/{asm.primary_accession}",
            engine_used=engine_used,
            status=DownloadStatus.COMPLETED,
            total_bytes=total_sz,
            downloaded_bytes=total_sz,
        ))
        prot_file = files.get("protein_fasta")
        if prot_file and prot_file.exists():
            self.ingest_protein_fasta(project_id, asm, prot_file)
        self.repo.add_app_log(
            "INFO",
            "download",
            f"Downloaded formats [{', '.join(include_types)}] for {target_acc} ({format_size(total_sz)})",
            project_id=project_id,
        )
        return files

    def retry_failed_downloads(
        self,
        project_id: int,
        max_workers: Optional[int] = None,
        task_handle: Optional[TaskHandle] = None,
        on_progress: Optional[Callable[[float, str], None]] = None,
    ) -> Dict[str, Any]:
        failed_jobs = [
            j for j in self.repo.list_downloads(project_id)
            if j.status == DownloadStatus.FAILED and j.category != "export"
        ]
        total = len(failed_jobs)
        if total == 0:
            return {"total": 0, "succeeded": 0, "failed": 0, "errors": []}

        asms_by_id = {a.id: a for a in self.repo.list_assemblies(project_id) if a.id is not None}
        tracker = _BatchProgressTracker(total, on_progress)
        workers = self._worker_count(max_workers, total)
        succeeded = 0
        failed = 0
        errors: List[str] = []

        def _retry_one(job: DownloadJob) -> tuple[bool, str]:
            if task_handle:
                task_handle.wait_if_paused()
                if task_handle.is_cancelled():
                    return False, f"{job.accession}: Cancelled"
            try:
                if job.category == "protein" or job.asset_type.startswith("wp_protein"):
                    include_genome = job.asset_type == "wp_protein_and_genome"
                    dest_dir = Path(job.destination_path) if job.destination_path else (
                        self.downloads_dir / f"project_{project_id}" / "wp_proteins" / job.accession
                    )
                    res = self.ncbi.download_wp_protein_package(
                        protein_accession=job.accession,
                        dest_dir=dest_dir,
                        include_full_genome=include_genome,
                        task_handle=task_handle,
                    )
                    prot_file = Path(res["files"]["protein_fasta"])
                    total_sz = sum(Path(p).stat().st_size for p in res["files"].values() if Path(p).is_file())
                    job.status = DownloadStatus.COMPLETED
                    job.checksum_actual = compute_sha256(prot_file) if prot_file.exists() else None
                    job.total_bytes = total_sz
                    job.downloaded_bytes = total_sz
                    job.retries += 1
                    job.error_message = None
                    self.repo.upsert_download_job(job)
                    tracker.mark_finished(job.accession, f"Retried {job.accession} OK")
                    return True, job.accession

                asm = asms_by_id.get(job.assembly_id) if job.assembly_id else None
                if job.asset_type == "protein_fasta" and asm is not None:
                    self.ensure_assembly_proteins(
                        project_id,
                        asm,
                        task_handle=task_handle,
                        on_transfer=lambda dp, k=job.accession: tracker.update_item(k, dp),
                    )
                    tracker.mark_finished(job.accession, f"Retried {job.accession} OK")
                    return True, job.accession

                if "," in job.asset_type and asm is not None:
                    inc = [t.strip() for t in job.asset_type.split(",") if t.strip()]
                    self.download_assembly_formats(
                        project_id,
                        asm,
                        inc,
                        task_handle=task_handle,
                        on_progress=lambda pct, msg, k=job.accession: tracker.update_item(
                            k, DownloadProgress(0, 0, 0.0, None, pct)
                        ),
                    )
                    tracker.mark_finished(job.accession, f"Retried {job.accession} OK")
                    return True, job.accession

                if asm is not None:
                    outcome = self._download_single_assembly(project_id, asm, tracker, task_handle)
                    return (outcome == "succeeded"), (job.accession if outcome == "succeeded" else f"{job.accession}: Download failed")

                dest_dir = Path(job.destination_path) if job.destination_path else (
                    self.downloads_dir / f"project_{project_id}" / job.accession
                )
                dest_dir.mkdir(parents=True, exist_ok=True)
                files, eng = self.ncbi.download_assembly(
                    job.accession,
                    dest_dir,
                    task_handle=task_handle,
                    on_progress=lambda dp, k=job.accession: tracker.update_item(k, dp),
                )
                total_sz = sum(p.stat().st_size for p in files.values() if isinstance(p, Path) and p.exists())
                job.engine_used = eng
                job.status = DownloadStatus.COMPLETED
                job.total_bytes = total_sz
                job.downloaded_bytes = total_sz
                job.retries += 1
                job.error_message = None
                self.repo.upsert_download_job(job)
                tracker.mark_finished(job.accession, f"Retried {job.accession} OK")
                return True, job.accession
            except Exception as exc:
                job.status = DownloadStatus.FAILED
                job.retries += 1
                job.error_message = str(exc)
                self.repo.upsert_download_job(job)
                tracker.mark_finished(job.accession, f"Retry failed: {job.accession}")
                return False, f"{job.accession}: {exc}"

        if workers == 1:
            for job in failed_jobs:
                ok, info = _retry_one(job)
                if ok:
                    succeeded += 1
                else:
                    failed += 1
                    errors.append(info)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_retry_one, j) for j in failed_jobs]
                for fut in as_completed(futures):
                    ok, info = fut.result()
                    if ok:
                        succeeded += 1
                    else:
                        failed += 1
                        errors.append(info)

        self.repo.add_app_log(
            "INFO" if failed == 0 else "WARNING",
            "download",
            f"Retry failed downloads finished: {succeeded}/{total} succeeded, {failed} failed.",
            project_id=project_id,
        )
        return {"total": total, "succeeded": succeeded, "failed": failed, "errors": errors}

    def _find_local_gff3(self, local_dir: Path) -> Optional[Path]:
        if not local_dir.exists():
            return None
        for pattern in ("*.gff3", "*.gff", "*.gff3.gz", "*.gff.gz"):
            found = list(local_dir.glob(pattern))
            if found:
                return found[0]
        return None

    def _enrich_from_local_gff3(self, project_id: int, asm: Assembly, fallback_dir: Optional[Path] = None) -> int:
        if not asm.id:
            return 0
        search_dir = Path(asm.local_dir) if asm.local_dir else fallback_dir
        if not search_dir:
            return 0
        gff = self._find_local_gff3(search_dir)
        if not gff:
            return 0
        gff_map = parse_gff3_protein_map(gff)
        return self.repo.update_protein_annotations(project_id, asm.id, gff_map)

    def _enrich_matches_from_ncbi_annotation(
        self, project_id: int, asm: Assembly, matches: List[ProteinMatch]
    ) -> None:
        if not matches or not asm.id:
            return
        needs = [
            m for m in matches
            if m.protein_accession != "ANALYSIS_FAILED"
            and (not m.locus_tag or not m.gene_type or not m.orientation or not m.genomic_location)
        ]
        if not needs:
            return
        acc_to_query = asm.refseq_accession or asm.primary_accession
        if not acc_to_query or acc_to_query.startswith("LOCAL_"):
            return

        ann_lookup: Dict[str, Dict[str, Any]] = {}
        queried_terms: set[str] = set()
        for m in needs:
            terms = [t for t in [m.wp_accession, m.gene_name, m.family_name] if t]
            for term in terms[:1]:
                low = term.lower()
                if low in queried_terms:
                    continue
                queried_terms.add(low)
                try:
                    rows = self.ncbi.get_annotation_report(acc_to_query, search_text=term, limit=50, best_effort=True)
                except Exception:
                    break
                for r in rows:
                    wp = r.get("wp_accession") or ""
                    lt = r.get("locus_tag") or ""
                    info = {
                        "locus_tag": lt,
                        "gene_name": r.get("symbol") or "",
                        "gene_type": r.get("gene_type") or "",
                        "orientation": r.get("orientation") or "",
                        "genomic_location": r.get("genomic_location") or "",
                        "length": int(r.get("length") or 0),
                    }
                    if wp:
                        ann_lookup[wp] = info
                    if lt:
                        ann_lookup[lt] = info

        if not ann_lookup:
            return

        self.repo.update_protein_annotations(project_id, asm.id, ann_lookup)
        for m in matches:
            info = ann_lookup.get(m.wp_accession or "") or ann_lookup.get(m.protein_accession) or ann_lookup.get(m.locus_tag or "")
            if not info:
                continue
            if not m.locus_tag and info.get("locus_tag"):
                m.locus_tag = info["locus_tag"]
            if not m.gene_name and info.get("gene_name"):
                m.gene_name = info["gene_name"]
            if not m.gene_type and info.get("gene_type"):
                m.gene_type = info["gene_type"]
            if not m.orientation and info.get("orientation"):
                m.orientation = info["orientation"]
            if not m.genomic_location and info.get("genomic_location"):
                m.genomic_location = info["genomic_location"]
            if not m.protein_length and info.get("length"):
                m.protein_length = int(info["length"])

    def ingest_protein_fasta(self, project_id: int, asm: Assembly, fasta_path: Path) -> int:
        assert asm.id is not None
        proteins = parse_protein_fasta(
            fasta_path=fasta_path,
            project_id=project_id,
            assembly_id=asm.id,
            organism_name=asm.organism_name,
            assembly_accession=asm.primary_accession,
            include_sequence=False,
        )
        count = self.repo.bulk_upsert_proteins(proteins)
        self._enrich_from_local_gff3(project_id, asm, fallback_dir=Path(fasta_path).parent)
        return count

    def run_protein_analysis(
        self,
        project_id: int,
        enable_annotation: bool = True,
        enable_blastp: bool = False,
        enable_hmmer: bool = False,
        incremental: bool = True,
        assembly_ids: Optional[List[int]] = None,
        family_ids: Optional[List[int]] = None,
        auto_download_missing: bool = True,
        task_handle: Optional[TaskHandle] = None,
        on_progress: Optional[Callable[[float, str], None]] = None,
    ) -> AnalysisRun:
        all_families = self.repo.list_protein_families(project_id)
        if family_ids:
            fset = set(family_ids)
            families = [f for f in all_families if f.id in fset]
        else:
            families = all_families

        if not families:
            raise ValueError("No protein families selected. Enter at least one protein name to search.")

        assemblies = self.repo.list_assemblies(project_id)
        if assembly_ids is not None:
            aset = set(assembly_ids)
            assemblies = [a for a in assemblies if a.id in aset]
        elif incremental:
            assemblies = [a for a in assemblies if a.analysis_status != AnalysisStatus.COMPLETED]

        if not assemblies and assembly_ids is not None:
            raise ValueError("No assemblies selected for analysis.")

        methods = [
            m for m, flag in [("ANNOTATION", enable_annotation), ("BLASTP", enable_blastp), ("HMMER", enable_hmmer)]
            if flag
        ]
        if not methods:
            methods = ["ANNOTATION"]
            enable_annotation = True

        run = self.repo.create_analysis_run(
            AnalysisRun(
                project_id=project_id,
                status=AnalysisStatus.RUNNING,
                methods_enabled=methods,
                total_assemblies=len(assemblies),
                parameters={
                    "families": [f.name for f in families],
                    "auto_download_missing": auto_download_missing,
                },
            )
        )

        if auto_download_missing and len(assemblies) > 1:
            missing = [a for a in assemblies if a.id is not None and not self.repo.list_proteins(project_id, assembly_id=a.id)]
            if len(missing) > 1:
                dl_tracker = _BatchProgressTracker(
                    len(missing),
                    (lambda p, m: on_progress(p * 0.5, f"Pre-downloading · {m}")) if on_progress else None,
                )
                workers = self._worker_count(None, len(missing))

                def _prefetch(a: Assembly):
                    try:
                        self.ensure_assembly_proteins(
                            project_id,
                            a,
                            task_handle=task_handle,
                            on_transfer=lambda dp, k=a.primary_accession: dl_tracker.update_item(k, dp),
                        )
                    except Exception as exc:
                        logger.warning("Parallel protein pre-fetch failed for %s: %s", a.primary_accession, exc)
                    finally:
                        dl_tracker.mark_finished(a.primary_accession)

                with ThreadPoolExecutor(max_workers=workers) as pool:
                    list(pool.map(_prefetch, missing))

        blast_runner = BlastpRunner(
            blastp_path=self.component_manager.get_executable_path("blast_plus"),
            makeblastdb_path=self._find_makeblastdb(),
        )
        hmmer_runner = HmmerRunner(
            hmmsearch_path=self.component_manager.get_executable_path("hmmer"),
            min_coverage=self._get_hmmer_min_coverage(),
        )

        failure_reasons: List[str] = []
        active_family_ids = [f.id for f in families if f.id is not None]

        for idx, asm in enumerate(assemblies):
            if task_handle:
                task_handle.wait_if_paused()
                if task_handle.is_cancelled():
                    break
            assert asm.id is not None
            self.repo.update_assembly_status(asm.id, analysis_status=AnalysisStatus.RUNNING)
            base_pct = (idx / max(len(assemblies), 1)) * 100.0

            def _status(msg: str, bp=base_pct):
                if on_progress:
                    on_progress(bp, msg)

            try:
                proteins = self.repo.list_proteins(project_id, assembly_id=asm.id)
                if not proteins:
                    if auto_download_missing:
                        self.ensure_assembly_proteins(project_id, asm, task_handle=task_handle, on_status=_status)
                        proteins = self.repo.list_proteins(project_id, assembly_id=asm.id)
                    elif asm.local_dir:
                        faa = self._find_local_protein_fasta(Path(asm.local_dir))
                        if faa:
                            self.ingest_protein_fasta(project_id, asm, faa)
                            proteins = self.repo.list_proteins(project_id, assembly_id=asm.id)

                if not proteins:
                    raise FileNotFoundError(
                        f"No indexed proteins or protein FASTA available for {asm.primary_accession}. "
                        f"Download the genome first or enable Auto-Download."
                    )

                if asm.local_dir and any(not p.genomic_location for p in proteins[:10]):
                    if self._enrich_from_local_gff3(project_id, asm) > 0:
                        proteins = self.repo.list_proteins(project_id, assembly_id=asm.id)

                _status(f"Searching {len(families)} protein(s) across {len(proteins):,} proteins in {asm.primary_accession}...")
                proteins_by_acc = {p.protein_accession: p for p in proteins}
                fasta_path = Path(proteins[0].sequence_file) if proteins[0].sequence_file else None
                raw_matches: List[ProteinMatch] = []

                for fam in families:
                    if enable_annotation:
                        raw_matches.extend(
                            search_proteins_by_annotation(
                                proteins,
                                fam,
                                analysis_run_id=run.id,
                                organism_name=asm.organism_name or "",
                            )
                        )
                    if enable_blastp and fam.reference_fasta and fasta_path and fasta_path.exists():
                        if blast_runner.is_available():
                            raw_matches.extend(blast_runner.run_blastp(
                                Path(fam.reference_fasta), fasta_path, fam, proteins_by_acc, run.id
                            ))
                        else:
                            self.repo.log_error(
                                "analysis_blastp",
                                "BLAST+ requested but not installed; skipped.",
                                project_id=project_id,
                                entity_ref=asm.primary_accession,
                                error_type="WARNING",
                            )
                    if enable_hmmer and fam.hmm_profile_path and fasta_path and fasta_path.exists():
                        if hmmer_runner.is_available():
                            raw_matches.extend(hmmer_runner.run_hmmsearch(
                                Path(fam.hmm_profile_path), fasta_path, fam, proteins_by_acc, run.id
                            ))
                        else:
                            self.repo.log_error(
                                "analysis_hmmer",
                                "HMMER requested but not installed; skipped.",
                                project_id=project_id,
                                entity_ref=asm.primary_accession,
                                error_type="WARNING",
                            )

                self.repo.clear_assembly_matches(project_id, asm.id, family_ids=active_family_ids)
                synthesized = synthesize_evidence(raw_matches)
                self._enrich_matches_from_ncbi_annotation(project_id, asm, synthesized)
                self.repo.bulk_upsert_matches(synthesized)
                self.repo.update_assembly_status(asm.id, analysis_status=AnalysisStatus.COMPLETED)
                run.completed_assemblies += 1

                if on_progress:
                    on_progress(
                        ((idx + 1) / len(assemblies)) * 100.0,
                        f"Completed {asm.primary_accession}: {len(synthesized)} match(es) found.",
                    )

            except Exception as exc:
                logger.error("Analysis failed for %s: %s", asm.primary_accession, exc)
                run.failed_assemblies += 1
                failure_reasons.append(f"{asm.primary_accession}: {exc}")
                self.repo.update_assembly_status(asm.id, analysis_status=AnalysisStatus.FAILED)
                self.repo.log_error(stage="analysis", message=str(exc), project_id=project_id, entity_ref=asm.primary_accession)
                for fam in families:
                    self.repo.bulk_upsert_matches([
                        ProteinMatch(
                            project_id=project_id,
                            analysis_run_id=run.id,
                            assembly_id=asm.id,
                            family_id=fam.id or 0,
                            family_name=fam.name,
                            protein_accession="ANALYSIS_FAILED",
                            match_method=MatchMethod.ANNOTATION,
                            confidence=MatchConfidence.ANALYSIS_FAILED,
                            notes=str(exc),
                        )
                    ])
                if on_progress:
                    on_progress(((idx + 1) / len(assemblies)) * 100.0, f"FAILED {asm.primary_accession}: {exc}")

        all_run_matches = self.repo.list_protein_matches(
            project_id,
            assembly_ids=[a.id for a in assemblies if a.id is not None],
        )
        if all_run_matches:
            before_notes = {m.id: m.notes for m in all_run_matches}
            flag_length_outliers(all_run_matches)
            changed = [m for m in all_run_matches if m.notes != before_notes.get(m.id)]
            if changed:
                self.repo.bulk_upsert_matches(changed)

        run.finished_at = utc_now_iso()
        if failure_reasons:
            run.error_message = "\n".join(failure_reasons)
        run.status = (
            AnalysisStatus.COMPLETED if run.failed_assemblies == 0
            else (AnalysisStatus.PARTIAL if run.completed_assemblies > 0 else AnalysisStatus.FAILED)
        )
        self.repo.update_analysis_run(run)
        return run

    def _find_local_protein_fasta(self, local_dir: Path) -> Optional[Path]:
        if not local_dir.exists():
            return None
        for pattern in ("*protein*.faa*", "*.faa", "*.faa.gz"):
            found = list(local_dir.glob(pattern))
            if found:
                return found[0]
        return None

    def _find_makeblastdb(self) -> Optional[str]:
        blastp = self.component_manager.get_executable_path("blast_plus")
        if not blastp:
            return None
        p = Path(blastp)
        cand = p.parent / ("makeblastdb.exe" if p.name.endswith(".exe") else "makeblastdb")
        return str(cand) if cand.is_file() else None
