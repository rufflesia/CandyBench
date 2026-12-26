from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from app.domain.models.entities import MatchConfidence, MatchMethod, Protein, ProteinFamily, ProteinMatch
from app.infrastructure.security.guards import SecurityViolationError
from app.infrastructure.tools.system_probe import subprocess_no_window_kwargs

SAFE_WSL_BIN_RE = re.compile(r'^[A-Za-z0-9_./-]+$')


def win_to_wsl_path(path: Path | str) -> str:
    raw = str(path).strip()
    if raw.startswith("/"):
        return raw
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", raw)
    if m:
        drive = m.group(1).lower()
        rest = m.group(2).replace("\\", "/")
        return f"/mnt/{drive}/{rest}"
    return raw.replace("\\", "/")


@dataclass
class HmmHit:
    target_name: str
    query_name: str
    evalue: float
    score: float
    bias: float
    description: str = ""
    coverage: Optional[float] = None


def parse_hmmer_tblout(tblout_text: str) -> List[HmmHit]:
    hits: List[HmmHit] = []
    for line in tblout_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 7:
            continue
        hits.append(
            HmmHit(
                target_name=parts[0],
                query_name=parts[2],
                evalue=float(parts[4]),
                score=float(parts[5]),
                bias=float(parts[6]),
                description=" ".join(parts[18:]) if len(parts) > 18 else "",
            )
        )
    return hits


def parse_hmmer_domtblout(domtblout_text: str) -> List[HmmHit]:
    best_by_target: Dict[str, HmmHit] = {}
    for line in domtblout_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 22:
            continue
        target_name = parts[0]
        query_name = parts[3]
        qlen = int(parts[5])
        full_evalue = float(parts[6])
        full_score = float(parts[7])
        full_bias = float(parts[8])
        hmm_from = int(parts[15])
        hmm_to = int(parts[16])
        cov = round(min(100.0, (max(0, hmm_to - hmm_from + 1) / max(qlen, 1)) * 100.0), 2)
        desc = " ".join(parts[22:]) if len(parts) > 22 else ""
        hit = HmmHit(
            target_name=target_name,
            query_name=query_name,
            evalue=full_evalue,
            score=full_score,
            bias=full_bias,
            description=desc,
            coverage=cov,
        )
        prev = best_by_target.get(target_name)
        if prev is None or hit.score > prev.score or (hit.score == prev.score and (hit.coverage or 0.0) > (prev.coverage or 0.0)):
            best_by_target[target_name] = hit
    return list(best_by_target.values())


class HmmerRunner:
    def __init__(
        self,
        hmmsearch_path: Optional[str],
        timeout: int = 300,
        min_coverage: float = 50.0,
    ) -> None:
        self.hmmsearch_path = hmmsearch_path
        self.timeout = timeout
        self.min_coverage = max(0.0, float(min_coverage))

    def is_wsl_bridge(self) -> bool:
        return bool(self.hmmsearch_path and self.hmmsearch_path.startswith("wsl:"))

    def is_available(self) -> bool:
        if not self.hmmsearch_path:
            return False
        if self.is_wsl_bridge():
            return True
        return Path(self.hmmsearch_path).is_file()

    def build_command(self, domtbl_path: Path, evalue: float, hmm_profile: Path, target_fasta: Path) -> List[str]:
        if self.is_wsl_bridge():
            assert self.hmmsearch_path is not None
            wsl_bin = self.hmmsearch_path.split(":", 1)[1].strip() or "hmmsearch"
            if not SAFE_WSL_BIN_RE.match(wsl_bin) or wsl_bin.startswith("-") or ".." in wsl_bin:
                raise SecurityViolationError(f"Blocked unsafe WSL binary path: '{wsl_bin}'")
            return [
                "wsl",
                wsl_bin,
                "--domtblout",
                win_to_wsl_path(domtbl_path.resolve()),
                "-E",
                str(evalue),
                win_to_wsl_path(hmm_profile.resolve()),
                win_to_wsl_path(target_fasta.resolve()),
            ]
        return [
            str(self.hmmsearch_path),
            "--domtblout",
            str(domtbl_path),
            "-E",
            str(evalue),
            str(hmm_profile),
            str(target_fasta),
        ]

    def run_hmmsearch(
        self,
        hmm_profile: Path,
        target_fasta: Path,
        family: ProteinFamily,
        proteins_by_acc: Dict[str, Protein],
        analysis_run_id: Optional[int] = None,
    ) -> List[ProteinMatch]:
        if not self.is_available():
            raise FileNotFoundError("Local HMMER executable (hmmsearch) is not installed.")
        with tempfile.TemporaryDirectory(prefix="candybench_hmmer_") as tmpdir:
            domtbl_path = Path(tmpdir) / "hits.domtblout"
            cmd = self.build_command(domtbl_path, family.evalue_threshold, hmm_profile, target_fasta)
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
                **subprocess_no_window_kwargs(),
            )
            if res.returncode != 0:
                raise RuntimeError(f"hmmsearch failed: {res.stderr.strip()}")
            dom_text = domtbl_path.read_text(encoding="utf-8", errors="replace") if domtbl_path.exists() else ""
            return self.hits_to_matches(parse_hmmer_domtblout(dom_text), family, proteins_by_acc, analysis_run_id)

    def _resolve_protein(self, target_name: str, proteins_by_acc: Dict[str, Protein]) -> Optional[Protein]:
        prot = proteins_by_acc.get(target_name)
        if prot is not None:
            return prot
        cleaned = target_name.split("|")[-1] if "|" in target_name else target_name
        if cleaned in proteins_by_acc:
            return proteins_by_acc[cleaned]
        for acc, p in proteins_by_acc.items():
            if acc in target_name or (p.wp_accession and p.wp_accession in target_name):
                return p
        return None

    def hits_to_matches(
        self,
        hits: List[HmmHit],
        family: ProteinFamily,
        proteins_by_acc: Dict[str, Protein],
        analysis_run_id: Optional[int] = None,
    ) -> List[ProteinMatch]:
        matches: List[ProteinMatch] = []
        seen: set[str] = set()
        for h in hits:
            if h.evalue > family.evalue_threshold:
                continue
            if h.coverage is not None and h.coverage < self.min_coverage:
                continue
            prot = self._resolve_protein(h.target_name, proteins_by_acc)
            if not prot:
                continue
            dedup_key = prot.protein_accession
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            conf = MatchConfidence.HIGH_CONFIDENCE if h.evalue <= 1e-10 else MatchConfidence.POSSIBLE
            via_note = " via WSL2" if self.is_wsl_bridge() else ""
            cov_note = f", cov={h.coverage:.1f}%" if h.coverage is not None else ""
            matches.append(
                ProteinMatch(
                    project_id=prot.project_id,
                    analysis_run_id=analysis_run_id,
                    assembly_id=prot.assembly_id,
                    protein_id=prot.id,
                    family_id=family.id or 0,
                    family_name=family.name,
                    protein_name=prot.protein_name,
                    protein_accession=prot.protein_accession,
                    wp_accession=prot.wp_accession,
                    gene_name=prot.gene_name,
                    locus_tag=prot.locus_tag,
                    gene_type=prot.gene_type,
                    orientation=prot.orientation,
                    genomic_location=prot.genomic_location,
                    protein_length=prot.length,
                    is_hypothetical=prot.is_hypothetical,
                    match_method=MatchMethod.HMMER,
                    coverage=h.coverage,
                    evalue=h.evalue,
                    bit_score=h.score,
                    domain_hit=h.query_name,
                    confidence=conf,
                    notes=f"HMMER{via_note} domain '{h.query_name}' (score={h.score:.1f}{cov_note}, E={h.evalue:.2e})",
                )
            )
        return matches
