from __future__ import annotations

import re
from typing import List, Optional

from app.domain.models.entities import MatchConfidence, MatchMethod, Protein, ProteinFamily, ProteinMatch


def _term_pattern(term: str) -> re.Pattern:
    escaped = re.escape(term.strip())
    return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.IGNORECASE)


def _expand_search_terms(family: ProteinFamily) -> List[str]:
    raw_terms = [family.name] + [s for s in family.synonyms if s and s.strip()]
    expanded: List[str] = []
    seen: set[str] = set()

    def _add(val: str) -> None:
        cleaned = val.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            expanded.append(cleaned)

    for t in raw_terms:
        _add(t)
        if "/" in t:
            for part in t.split("/"):
                if len(part.strip()) >= 2:
                    _add(part)
    return expanded


def search_proteins_by_annotation(
    proteins: List[Protein], family: ProteinFamily, analysis_run_id: Optional[int] = None,
) -> List[ProteinMatch]:
    terms = _expand_search_terms(family)
    patterns = [(t, _term_pattern(t)) for t in terms]
    matches: List[ProteinMatch] = []

    for prot in proteins:
        gene_val = (prot.gene_name or "").strip()
        searchable = f"{prot.protein_name} {prot.description} {gene_val}"
        matched_term: Optional[str] = None
        exact_gene_hit = False

        for term, pat in patterns:
            if gene_val and gene_val.lower() == term.lower():
                matched_term = term
                exact_gene_hit = True
                break
            if pat.search(searchable):
                matched_term = term
                break

        if matched_term:
            note = (
                f"Exact gene annotation match ('{matched_term}'); sequence/domain confirmation required."
                if exact_gene_hit
                else f"Annotation text match ('{matched_term}'); not sequence-confirmed."
            )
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
                    match_method=MatchMethod.ANNOTATION,
                    confidence=MatchConfidence.ANNOTATION_ONLY,
                    notes=note,
                )
            )
    return matches
