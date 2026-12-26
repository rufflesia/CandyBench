from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.analysis.fasta_parser import iter_fasta_records
from app.infrastructure.database.repository import DatabaseRepository
from app.infrastructure.security.guards import sanitize_spreadsheet_cell


@dataclass
class TableBuilderConfig:
    assembly_ids: List[int] = field(default_factory=list)
    family_names: Optional[List[str]] = None

    include_ncbi_id: bool = True
    include_db_source: bool = True
    include_organism: bool = True
    include_taxid: bool = False
    include_level: bool = True
    include_genome_size: bool = False
    include_access_date: bool = False

    include_protein_family: bool = True
    include_protein_name: bool = True
    include_wp_accession: bool = True
    include_gene: bool = True
    include_locus_tag: bool = True
    include_gene_type: bool = False
    include_orientation: bool = False
    include_genomic_location: bool = False
    include_length: bool = True
    include_hypothetical: bool = True
    include_method: bool = True
    include_confidence: bool = True
    include_scores: bool = False

    layout_mode: str = "auto"
    protein_value_mode: str = "wp_accession"
    multi_protein_mode: str = "separate"
    sort_order: str = "default"


def sort_assemblies_list(assemblies: list, sort_order: str = "default") -> list:
    if sort_order == "organism_asc":
        return sorted(
            assemblies,
            key=lambda a: ((a.organism_name or a.primary_accession or "").lower(), (a.primary_accession or "").lower()),
        )
    if sort_order == "organism_desc":
        return sorted(
            assemblies,
            key=lambda a: ((a.organism_name or a.primary_accession or "").lower(), (a.primary_accession or "").lower()),
            reverse=True,
        )
    if sort_order == "accession_asc":
        return sorted(assemblies, key=lambda a: (a.primary_accession or "").lower())
    return list(assemblies)


def _resolve_families(repo: DatabaseRepository, project_id: int, cfg: TableBuilderConfig) -> List[str]:
    if cfg.family_names is None:
        return [f.name for f in repo.list_protein_families(project_id)]
    return list(cfg.family_names)


def _format_hit_value(hit, cfg: TableBuilderConfig) -> str:
    wp = hit.wp_accession or hit.protein_accession
    name = hit.protein_name or wp
    if cfg.protein_value_mode == "presence":
        return "YES"
    if cfg.protein_value_mode == "protein_name":
        return name
    if cfg.protein_value_mode == "both":
        return f"{name} [{wp}]"
    if not cfg.include_wp_accession and cfg.include_protein_name:
        return name
    return wp


def _append_genome_headers(headers: List[str], cfg: TableBuilderConfig, single_mode: bool) -> None:
    if cfg.include_organism:
        headers.append("Organism")
    if cfg.include_ncbi_id:
        headers.append("NCBI_Accession" if single_mode else "NCBI_ID")
    if cfg.include_db_source:
        headers.append("Database")
    if cfg.include_taxid:
        headers.append("Taxonomy_ID")
    if cfg.include_level:
        headers.append("Assembly_Level")
    if cfg.include_genome_size:
        headers.append("Genome_Size")
    if cfg.include_access_date:
        headers.append("Access_Date")


def _append_genome_values(row: List[Any], asm, cfg: TableBuilderConfig) -> None:
    if cfg.include_organism:
        row.append(asm.organism_name or asm.primary_accession)
    if cfg.include_ncbi_id:
        row.append(asm.primary_accession)
    if cfg.include_db_source:
        row.append(asm.db_source)
    if cfg.include_taxid:
        row.append(asm.taxonomy_id or "")
    if cfg.include_level:
        row.append(asm.assembly_level or "")
    if cfg.include_genome_size:
        row.append(asm.genome_size or 0)
    if cfg.include_access_date:
        row.append((asm.accessed_at or "")[:10])


def _append_extra_family_headers(headers: List[str], fam: str, cfg: TableBuilderConfig) -> None:
    if cfg.include_gene:
        headers.append(f"{fam}_Gene")
    if cfg.include_locus_tag:
        headers.append(f"{fam}_Locus_Tag")
    if cfg.include_gene_type:
        headers.append(f"{fam}_Gene_Type")
    if cfg.include_orientation:
        headers.append(f"{fam}_Orientation")
    if cfg.include_genomic_location:
        headers.append(f"{fam}_Genomic_Location")
    if cfg.include_length:
        headers.append(f"{fam}_Length_aa")
    if cfg.include_hypothetical:
        headers.append(f"{fam}_Hypothetical")
    if cfg.include_method:
        headers.append(f"{fam}_Method")
    if cfg.include_confidence:
        headers.append(f"{fam}_Confidence")
    if cfg.include_scores:
        headers.extend([f"{fam}_Identity_%", f"{fam}_E_Value"])


def _join_unique(values: List[str]) -> str:
    seen: List[str] = []
    for v in values:
        if v and v not in seen:
            seen.append(v)
    return " / ".join(seen) if seen else "-"


def _append_extra_family_values(target: List[Any], hits: list, cfg: TableBuilderConfig) -> None:
    if cfg.include_gene:
        target.append(_join_unique([h.gene_name or "" for h in hits]))
    if cfg.include_locus_tag:
        target.append(_join_unique([h.locus_tag or "" for h in hits]))
    if cfg.include_gene_type:
        target.append(_join_unique([h.gene_type or "" for h in hits]))
    if cfg.include_orientation:
        target.append(_join_unique([h.orientation or "" for h in hits]))
    if cfg.include_genomic_location:
        target.append(_join_unique([h.genomic_location or "" for h in hits]))
    if cfg.include_length:
        target.append(_join_unique([str(h.protein_length) for h in hits]))
    if cfg.include_hypothetical:
        target.append(_join_unique(["YES" if h.is_hypothetical else "NO" for h in hits]))
    if cfg.include_method:
        target.append(_join_unique([h.match_method.value for h in hits]))
    if cfg.include_confidence:
        target.append(_join_unique([h.confidence.value for h in hits]))
    if cfg.include_scores:
        target.append(_join_unique([f"{h.identity:.1f}" for h in hits if h.identity is not None]))
        target.append(_join_unique([f"{h.evalue:.2e}" for h in hits if h.evalue is not None]))


def build_custom_table(
    repo: DatabaseRepository,
    project_id: int,
    cfg: TableBuilderConfig,
) -> Tuple[str, List[str], List[List[Any]]]:
    all_asms = repo.list_assemblies(project_id)
    selected_asms = [a for a in all_asms if a.id in set(cfg.assembly_ids)] if cfg.assembly_ids else all_asms
    selected_asms = sort_assemblies_list(selected_asms, cfg.sort_order)
    if not selected_asms:
        return "empty", [], []

    selected_ids = [a.id for a in selected_asms if a.id is not None]
    asm_by_id = {a.id: a for a in selected_asms if a.id is not None}
    all_matches = repo.list_protein_matches(project_id, assembly_ids=selected_ids)
    chosen_fams = _resolve_families(repo, project_id, cfg)
    chosen_fam_set = set(chosen_fams)

    use_detail = (
        cfg.layout_mode == "detail"
        or (cfg.layout_mode == "auto" and len(selected_asms) == 1)
    )

    if use_detail:
        headers: List[str] = []
        _append_genome_headers(headers, cfg, single_mode=True)
        if cfg.include_protein_family:
            headers.append("Protein_Family")
        if cfg.include_protein_name:
            headers.append("Protein_Name")
        if cfg.include_wp_accession:
            headers.append("WP_Accession")
        if cfg.include_gene:
            headers.append("Gene")
        if cfg.include_locus_tag:
            headers.append("Locus_Tag")
        if cfg.include_gene_type:
            headers.append("Gene_Type")
        if cfg.include_orientation:
            headers.append("Orientation")
        if cfg.include_genomic_location:
            headers.append("Genomic_Location")
        if cfg.include_length:
            headers.append("Length_aa")
        if cfg.include_hypothetical:
            headers.append("Hypothetical")
        if cfg.include_method:
            headers.append("Method")
        if cfg.include_confidence:
            headers.append("Confidence")
        if cfg.include_scores:
            headers.extend(["Identity_%", "Coverage_%", "E_Value"])

        if cfg.family_names is not None and len(chosen_fams) == 0:
            filtered = []
        else:
            filtered = [
                m for m in all_matches
                if m.protein_accession != "ANALYSIS_FAILED"
                and (not chosen_fam_set or m.family_name in chosen_fam_set)
            ]

        asm_order = {a.id: idx for idx, a in enumerate(selected_asms) if a.id is not None}
        if cfg.sort_order != "default":
            filtered = sorted(
                filtered,
                key=lambda m: (
                    asm_order.get(m.assembly_id, 10**9),
                    (m.family_name or "").lower(),
                    (m.protein_name or "").lower(),
                ),
            )
        rows: List[List[Any]] = []
        for m in filtered:
            asm = asm_by_id.get(m.assembly_id)
            if asm is None:
                continue
            row: List[Any] = []
            _append_genome_values(row, asm, cfg)
            if cfg.include_protein_family:
                row.append(m.family_name)
            if cfg.include_protein_name:
                row.append(m.protein_name)
            if cfg.include_wp_accession:
                row.append(m.wp_accession or m.protein_accession)
            if cfg.include_gene:
                row.append(m.gene_name or "")
            if cfg.include_locus_tag:
                row.append(m.locus_tag or "")
            if cfg.include_gene_type:
                row.append(m.gene_type or "")
            if cfg.include_orientation:
                row.append(m.orientation or "")
            if cfg.include_genomic_location:
                row.append(m.genomic_location or "")
            if cfg.include_length:
                row.append(m.protein_length)
            if cfg.include_hypothetical:
                row.append("YES" if m.is_hypothetical else "NO")
            if cfg.include_method:
                row.append(m.match_method.value)
            if cfg.include_confidence:
                row.append(m.confidence.value)
            if cfg.include_scores:
                row.extend([
                    "" if m.identity is None else round(m.identity, 2),
                    "" if m.coverage is None else round(m.coverage, 2),
                    "" if m.evalue is None else f"{m.evalue:.2e}",
                ])
            rows.append(row)
        return "single_genome", headers, rows

    headers = []
    _append_genome_headers(headers, cfg, single_mode=False)

    by_asm_fam: Dict[tuple[int, str], list] = defaultdict(list)
    for m in all_matches:
        if m.protein_accession != "ANALYSIS_FAILED":
            by_asm_fam[(m.assembly_id, m.family_name)].append(m)

    show_primary = cfg.include_protein_family or cfg.include_wp_accession or cfg.include_protein_name

    if cfg.multi_protein_mode == "copies_slash":
        if chosen_fams:
            headers.extend(["Total_Copies", "Matched_Proteins_WP"])
        for fam in chosen_fams:
            headers.append(f"{fam}_Copies")
            if show_primary:
                headers.append(f"{fam}_WP_IDs")
            _append_extra_family_headers(headers, fam, cfg)
    else:
        for fam in chosen_fams:
            if show_primary:
                headers.append(fam)
            _append_extra_family_headers(headers, fam, cfg)

    rows = []
    for asm in selected_asms:
        assert asm.id is not None
        row = []
        _append_genome_values(row, asm, cfg)

        if cfg.multi_protein_mode == "copies_slash":
            all_vals: List[str] = []
            per_fam_cells: List[Any] = []
            total_copies = 0
            for fam in chosen_fams:
                hits = by_asm_fam.get((asm.id, fam), [])
                vals = [_format_hit_value(h, cfg) for h in hits]
                total_copies += len(hits)
                all_vals.extend(vals)
                per_fam_cells.append(len(hits))
                if show_primary:
                    per_fam_cells.append(" / ".join(vals) if vals else "-")
                _append_extra_family_values(per_fam_cells, hits, cfg)
            if chosen_fams:
                row.extend([total_copies, " / ".join(all_vals) if all_vals else "-"])
                row.extend(per_fam_cells)
        else:
            for fam in chosen_fams:
                hits = by_asm_fam.get((asm.id, fam), [])
                if show_primary:
                    if cfg.protein_value_mode == "presence":
                        row.append("YES" if hits else "NO")
                    else:
                        vals = [_format_hit_value(h, cfg) for h in hits]
                        row.append(" / ".join(vals) if vals else "-")
                _append_extra_family_values(row, hits, cfg)
        rows.append(row)

    return "multi_genome", headers, rows


def export_custom_table_csv(headers: List[str], rows: List[List[Any]], output_path: Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    safe_headers = [sanitize_spreadsheet_cell(h) for h in headers]
    safe_rows = [[sanitize_spreadsheet_cell(cell) for cell in r] for r in rows]
    with open(output_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(safe_headers)
        w.writerows(safe_rows)
    return output_path


def export_custom_table_excel(headers: List[str], rows: List[List[Any]], output_path: Path, title: str = "Custom_Table") -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append([sanitize_spreadsheet_cell(h) for h in headers])
    for r in rows:
        ws.append([sanitize_spreadsheet_cell(cell) for cell in r])

    hdr_fill = PatternFill("solid", fgColor="1E3A5F")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    zebra = PatternFill("solid", fgColor="F4F7FA")
    border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )
    ws.freeze_panes = "A2"
    if ws.max_column >= 1 and ws.max_row >= 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
    for c in range(1, ws.max_column + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
    for r_i in range(2, ws.max_row + 1):
        for c_i in range(1, ws.max_column + 1):
            cell = ws.cell(row=r_i, column=c_i)
            if r_i % 2 == 0:
                cell.fill = zebra
            cell.font = Font(name="Calibri", size=10)
            cell.border = border
    for c_i in range(1, ws.max_column + 1):
        letter = get_column_letter(c_i)
        max_len = max((len(str(ws.cell(row=r, column=c_i).value or "")) for r in range(1, min(ws.max_row + 1, 500))), default=10)
        ws.column_dimensions[letter].width = max(12, min(45, max_len + 4))

    wb.save(output_path)
    return output_path


def _find_assembly_fasta(asm, proteins_list) -> Optional[Path]:
    for p in proteins_list:
        if p.sequence_file and Path(p.sequence_file).is_file():
            return Path(p.sequence_file)
    if asm.local_dir:
        d = Path(asm.local_dir)
        if d.exists():
            for pat in ("*protein*.faa*", "*.faa", "*.faa.gz", "*.fasta", "*.fna"):
                found = list(d.glob(pat))
                if found:
                    return found[0]
    return None


def export_custom_table_fasta(
    repo: DatabaseRepository,
    project_id: int,
    cfg: TableBuilderConfig,
    output_path: Path,
) -> Tuple[Path, int, List[str]]:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    all_asms = repo.list_assemblies(project_id)
    selected_asms = [a for a in all_asms if a.id in set(cfg.assembly_ids)] if cfg.assembly_ids else all_asms
    selected_asms = sort_assemblies_list(selected_asms, cfg.sort_order)
    if not selected_asms:
        raise ValueError("Select at least one genome to export FASTA.")

    chosen_fams = _resolve_families(repo, project_id, cfg)
    chosen_fam_set = set(chosen_fams)
    selected_ids = [a.id for a in selected_asms if a.id is not None]
    all_matches = repo.list_protein_matches(project_id, assembly_ids=selected_ids)

    matches_by_asm: Dict[int, list] = defaultdict(list)
    for m in all_matches:
        if m.protein_accession == "ANALYSIS_FAILED":
            continue
        if chosen_fam_set and m.family_name not in chosen_fam_set:
            continue
        matches_by_asm[m.assembly_id].append(m)

    fasta_blocks: List[str] = []
    warnings: List[str] = []
    written_count = 0

    for asm in selected_asms:
        assert asm.id is not None
        asm_proteins = repo.list_proteins(project_id, assembly_id=asm.id)
        fasta_src = _find_assembly_fasta(asm, asm_proteins)
        if not fasta_src:
            warnings.append(f"No local FASTA file found for {asm.primary_accession}.")
            continue

        target_hits = matches_by_asm.get(asm.id, [])
        if cfg.family_names is not None and len(chosen_fams) > 0:
            wanted_ids = {
                acc for h in target_hits for acc in (h.protein_accession, h.wp_accession) if acc
            }
            hit_lookup = {}
            for h in target_hits:
                hit_lookup[h.protein_accession] = h
                if h.wp_accession:
                    hit_lookup[h.wp_accession] = h
            if not wanted_ids:
                warnings.append(f"No matched proteins for selected families in {asm.primary_accession}.")
                continue
        else:
            wanted_ids = None
            hit_lookup = {}

        seen_in_asm: set[str] = set()
        for rec_id, desc, seq in iter_fasta_records(fasta_src):
            clean_id = rec_id.split("|")[-1] if "|" in rec_id else rec_id
            matched_hit = hit_lookup.get(rec_id) or hit_lookup.get(clean_id)
            if wanted_ids is not None:
                if matched_hit is None:
                    for wid in wanted_ids:
                        if wid in rec_id or wid in desc:
                            matched_hit = hit_lookup.get(wid)
                            break
                if matched_hit is None:
                    continue

            dedup_key = (matched_hit.wp_accession or matched_hit.protein_accession) if matched_hit else clean_id
            if dedup_key in seen_in_asm:
                continue
            seen_in_asm.add(dedup_key)

            header_parts: List[str] = [dedup_key]
            if cfg.include_ncbi_id:
                header_parts.append(asm.primary_accession)
            if cfg.include_organism:
                header_parts.append(asm.organism_name or asm.primary_accession)
            if matched_hit is not None:
                if cfg.include_protein_family:
                    header_parts.append(matched_hit.family_name)
                if cfg.include_protein_name and matched_hit.protein_name:
                    header_parts.append(matched_hit.protein_name)
                if cfg.include_gene and matched_hit.gene_name:
                    header_parts.append(f"gene={matched_hit.gene_name}")
                if cfg.include_locus_tag and matched_hit.locus_tag:
                    header_parts.append(f"locus_tag={matched_hit.locus_tag}")
                if cfg.include_genomic_location and matched_hit.genomic_location:
                    header_parts.append(f"loc={matched_hit.genomic_location}")
                if cfg.include_orientation and matched_hit.orientation:
                    header_parts.append(f"strand={matched_hit.orientation}")
                if cfg.include_confidence:
                    header_parts.append(matched_hit.confidence.value)
            else:
                rest = desc[len(rec_id):].strip() if desc.startswith(rec_id) else desc
                if rest:
                    header_parts.append(rest)

            header_line = ">" + " | ".join(p for p in header_parts if p)
            seq_clean = seq.replace("*", "").strip()
            wrapped = "\n".join(seq_clean[i:i + 80] for i in range(0, len(seq_clean), 80))
            fasta_blocks.append(f"{header_line}\n{wrapped}\n")
            written_count += 1

    if written_count == 0:
        detail = "\n".join(warnings) if warnings else "No matching sequences found on disk."
        raise ValueError(f"Could not export FASTA sequences:\n{detail}")

    output_path.write_text("".join(fasta_blocks), encoding="utf-8")
    return output_path, written_count, warnings
