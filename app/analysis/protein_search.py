from __future__ import annotations

import re
from collections import defaultdict
from statistics import median
from typing import List, Optional, Tuple

from app.analysis.protein_dictionary import get_family_exclude_terms, resolve_homonym_terms
from app.domain.models.entities import MatchConfidence, MatchMethod, Protein, ProteinFamily, ProteinMatch


BRACKET_META_RE = re.compile(r"\[[^\]]+\]")

MODIFIER_PATTERNS = (
    re.compile(r"\btranscriptional\s+regulator\b", re.IGNORECASE),
    re.compile(r"\boperon\s+regulator\b", re.IGNORECASE),
    re.compile(r"\bresponse\s+regulator\b", re.IGNORECASE),
    re.compile(r"\bregulator\s+of\b", re.IGNORECASE),
    re.compile(r"\b(?:repressor|activator|inhibitor)\b", re.IGNORECASE),
    re.compile(r"\bbinding\s+protein\b", re.IGNORECASE),
    re.compile(r"\banti-[A-Za-z0-9]+\b", re.IGNORECASE),
    re.compile(r"\bchaperone\s+for\b", re.IGNORECASE),
)

PRODUCT_CONTEXT_WORDS = ("protein", "family", "subunit", "factor", "synthase", "domain", "precursor", "enzyme", "shock")


def _clean_product_name(protein_name: str) -> str:
    cleaned = BRACKET_META_RE.sub(" ", protein_name or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _strict_pattern(term: str, case_sensitive: bool = False) -> re.Pattern:
    escaped = re.escape(term.strip())
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(rf"(?<![A-Za-z0-9_-]){escaped}(?![A-Za-z0-9_-])", flags)


def _expand_search_terms(family: ProteinFamily, organism_name: str = "") -> Tuple[List[str], Optional[str]]:
    raw_terms, homonym_note = resolve_homonym_terms(family.name, family.synonyms, organism_name=organism_name)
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
                p = part.strip()
                if len(p) >= 3:
                    _add(p)
    return expanded, homonym_note


def _is_modifier_false_positive(product: str, matched_term: str, query_terms: List[str]) -> bool:
    if len(matched_term.strip()) > 6 or " " in matched_term.strip():
        return False
    query_blob = " ".join(query_terms).lower()
    for pat in MODIFIER_PATTERNS:
        if pat.search(product) and not pat.search(query_blob):
            return True
    return False


def _match_short_symbol_in_product(term: str, product: str) -> bool:
    if not product:
        return False
    if _strict_pattern(term, case_sensitive=True).search(product):
        return True
    if term.isupper():
        return False
    title_variant = term[0].upper() + term[1:]
    if _strict_pattern(title_variant, case_sensitive=True).search(product):
        return True
    m = _strict_pattern(term, case_sensitive=False).search(product)
    if m:
        prod_low = product.lower()
        if any(w in prod_low for w in PRODUCT_CONTEXT_WORDS):
            return True
    return False


def search_proteins_by_annotation(
    proteins: List[Protein],
    family: ProteinFamily,
    analysis_run_id: Optional[int] = None,
    organism_name: str = "",
) -> List[ProteinMatch]:
    org_hint = organism_name or (proteins[0].organism_name if proteins else "")
    terms, homonym_note = _expand_search_terms(family, organism_name=org_hint)
    excludes = get_family_exclude_terms(family.name, organism_name=org_hint)
    compiled = [(t, _strict_pattern(t, case_sensitive=False)) for t in terms]
    matches: List[ProteinMatch] = []

    for prot in proteins:
        gene_val = (prot.gene_name or "").strip()
        product_clean = _clean_product_name(prot.protein_name)
        product_low = product_clean.lower()

        if excludes and any(ex in product_low for ex in excludes):
            continue

        matched_term: Optional[str] = None
        match_tier = ""

        for term, pat in compiled:
            if gene_val and gene_val.lower() == term.lower():
                matched_term = term
                match_tier = "exact_gene"
                break

        if not matched_term and product_clean:
            for term, pat in compiled:
                is_short = (" " not in term) and (len(term) <= 3)
                hit = _match_short_symbol_in_product(term, product_clean) if is_short else bool(pat.search(product_clean))
                if not hit:
                    continue
                if _is_modifier_false_positive(product_clean, term, terms):
                    continue
                matched_term = term
                match_tier = "short_symbol" if is_short else "product_match"
                break

        if matched_term:
            if match_tier == "exact_gene":
                note = f"Exact gene match ('{matched_term}'); sequence/domain confirmation recommended."
            elif match_tier == "short_symbol":
                note = f"Short-symbol text match ('{matched_term}'); verify via BLASTp or HMMER."
            else:
                note = f"Exact product/synonym match ('{matched_term}'); not sequence-confirmed."
            if homonym_note:
                note = f"{note} [{homonym_note}]"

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


def flag_length_outliers(matches: List[ProteinMatch]) -> List[ProteinMatch]:
    by_family: dict[str, List[ProteinMatch]] = defaultdict(list)
    for m in matches:
        if m.protein_accession != "ANALYSIS_FAILED" and m.protein_length > 0:
            by_family[m.family_name].append(m)

    for fam, group in by_family.items():
        if len(group) < 3:
            continue
        med = float(median([m.protein_length for m in group]))
        if med <= 0:
            continue
        low_cut = med * 0.45
        high_cut = med * 2.2
        for m in group:
            if m.protein_length < low_cut or m.protein_length > high_cut:
                tag = f"[Length Outlier: {m.protein_length} aa vs cohort median {med:.0f} aa]"
                if tag not in (m.notes or ""):
                    m.notes = f"{m.notes} {tag}".strip()
    return matches
