from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.analysis.domain_analysis import best_confidence
from app.domain.models.entities import MatchConfidence
from app.infrastructure.database.repository import DatabaseRepository


@dataclass
class HeatmapData:
    organisms: List[str] = field(default_factory=list)
    accessions: List[str] = field(default_factory=list)
    families: List[str] = field(default_factory=list)
    counts: List[List[int]] = field(default_factory=list)
    confidences: List[List[str]] = field(default_factory=list)
    wp_lists: List[List[str]] = field(default_factory=list)
    family_prevalence: List[Tuple[str, int, int]] = field(default_factory=list)
    confidence_counts: Dict[str, int] = field(default_factory=dict)
    total_genomes: int = 0
    total_matches: int = 0


def build_heatmap_data(
    repo: DatabaseRepository,
    project_id: int,
    assembly_ids: Optional[List[int]] = None,
    family_names: Optional[List[str]] = None,
    sort_order: str = "default",
) -> HeatmapData:
    from app.reporting.table_builder import sort_assemblies_list
    all_asms = repo.list_assemblies(project_id)
    selected_asms = [a for a in all_asms if a.id in set(assembly_ids)] if assembly_ids else all_asms
    selected_asms = sort_assemblies_list(selected_asms, sort_order)
    if not selected_asms:
        return HeatmapData()

    all_fams = repo.list_protein_families(project_id)
    chosen_fams = list(family_names) if family_names is not None else [f.name for f in all_fams]

    sel_ids = [a.id for a in selected_asms if a.id is not None]
    matches = [
        m for m in repo.list_protein_matches(project_id, assembly_ids=sel_ids)
        if m.protein_accession != "ANALYSIS_FAILED"
    ]

    by_cell: Dict[Tuple[int, str], list] = defaultdict(list)
    conf_counter: Counter[str] = Counter()
    chosen_set = set(chosen_fams)

    for m in matches:
        if chosen_set and m.family_name not in chosen_set:
            continue
        by_cell[(m.assembly_id, m.family_name)].append(m)
        conf_counter[m.confidence.value] += 1

    organisms: List[str] = []
    accessions: List[str] = []
    counts: List[List[int]] = []
    confidences: List[List[str]] = []
    wp_lists: List[List[str]] = []
    fam_genome_hits: Dict[str, int] = {f: 0 for f in chosen_fams}

    for asm in selected_asms:
        assert asm.id is not None
        organisms.append(asm.organism_name or asm.primary_accession)
        accessions.append(asm.primary_accession)
        row_cnt: List[int] = []
        row_conf: List[str] = []
        row_wp: List[str] = []
        for fam in chosen_fams:
            hits = by_cell.get((asm.id, fam), [])
            c = len(hits)
            row_cnt.append(c)
            if c > 0:
                fam_genome_hits[fam] += 1
                row_conf.append(best_confidence([h.confidence for h in hits]).value)
                wps = list(dict.fromkeys((h.wp_accession or h.protein_accession) for h in hits))
                row_wp.append(" / ".join(wps))
            else:
                row_conf.append(MatchConfidence.NO_MATCH.value)
                row_wp.append("-")
        counts.append(row_cnt)
        confidences.append(row_conf)
        wp_lists.append(row_wp)

    total_g = len(selected_asms)
    prevalence = [(f, fam_genome_hits.get(f, 0), total_g) for f in chosen_fams]

    return HeatmapData(
        organisms=organisms,
        accessions=accessions,
        families=chosen_fams,
        counts=counts,
        confidences=confidences,
        wp_lists=wp_lists,
        family_prevalence=prevalence,
        confidence_counts=dict(conf_counter),
        total_genomes=total_g,
        total_matches=sum(conf_counter.values()),
    )


def _cell_colors(count: int, mode: str, theme: str) -> Tuple[str, str]:
    is_dark = theme == "dark"
    if count <= 0:
        return ("#1C2B23", "#7F968B") if is_dark else ("#EDF3F0", "#7D8F86")
    if mode == "presence":
        return ("#2C855B", "#F3FAF6") if is_dark else ("#1F9D63", "#FFFFFF")
    if count == 1:
        return ("#4F7E5F", "#F4FAF6") if is_dark else ("#57AC7D", "#FFFFFF")
    if count == 2:
        return ("#D49542", "#1B150A") if is_dark else ("#F6B247", "#2B1B05")
    return ("#D46D2A", "#FFFFFF") if is_dark else ("#DE7322", "#FFFFFF")


def render_heatmap_svg(
    data: HeatmapData,
    mode: str = "copy_number",
    theme: str = "light",
    title: str = "Protein Family Distribution Heatmap",
) -> str:
    is_dark = theme == "dark"
    bg = "#151B18" if is_dark else "#FFFFFF"
    fg = "#E3EBE7" if is_dark else "#1C2621"
    muted = "#8FA198" if is_dark else "#5C6C64"
    border = "#24302A" if is_dark else "#E1E9E5"

    n_rows = len(data.organisms)
    n_cols = len(data.families)
    if n_rows == 0 or n_cols == 0:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="520" height="120">'
            f'<rect width="100%" height="100%" fill="{bg}"/>'
            f'<text x="20" y="64" fill="{muted}" font-family="Segoe UI, Arial, sans-serif" font-size="13">'
            f'Select genomes and protein families to generate heatmap.</text></svg>'
        )

    left_margin = 240
    top_margin = 84
    cell_w = 68
    cell_h = 28
    right_margin = 28
    bottom_margin = 48

    width = max(540, left_margin + n_cols * cell_w + right_margin)
    height = top_margin + n_rows * cell_h + bottom_margin

    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="100%" height="100%" fill="{bg}" rx="10"/>',
        f'<text x="18" y="28" fill="{fg}" font-family="Segoe UI, Inter, Arial, sans-serif" font-size="15" font-weight="700">{escape(title)}</text>',
        f'<text x="18" y="46" fill="{muted}" font-family="Segoe UI, Inter, Arial, sans-serif" font-size="11.5">'
        f'Mode: {"Presence / Absence" if mode == "presence" else "Copy Number"} · {n_rows} genomes × {n_cols} protein families · {data.total_matches} total hits</text>',
    ]

    for c_i, fam in enumerate(data.families):
        cx = left_margin + c_i * cell_w + cell_w / 2.0
        short_fam = fam if len(fam) <= 10 else fam[:9] + "…"
        parts.append(
            f'<text x="{cx:.1f}" y="{top_margin - 12}" text-anchor="middle" fill="{fg}" '
            f'font-family="Segoe UI, Inter, Arial, sans-serif" font-size="11.5" font-weight="600">{escape(short_fam)}</text>'
        )

    for r_i, org in enumerate(data.organisms):
        y = top_margin + r_i * cell_h
        label = org if len(org) <= 32 else org[:31] + "…"
        parts.append(
            f'<text x="{left_margin - 10}" y="{y + cell_h * 0.65:.1f}" text-anchor="end" fill="{fg}" '
            f'font-family="Segoe UI, Inter, Arial, sans-serif" font-size="11.5">{escape(label)}</text>'
        )
        for c_i in range(n_cols):
            x = left_margin + c_i * cell_w
            cnt = data.counts[r_i][c_i]
            fill_col, txt_col = _cell_colors(cnt, mode, theme)
            cell_txt = ("✓" if cnt > 0 else "–") if mode == "presence" else (str(cnt) if cnt > 0 else "0")
            parts.append(
                f'<rect x="{x + 2}" y="{y + 2}" width="{cell_w - 4}" height="{cell_h - 4}" rx="5" '
                f'fill="{fill_col}" stroke="{border}" stroke-width="1"/>'
            )
            parts.append(
                f'<text x="{x + cell_w / 2.0:.1f}" y="{y + cell_h * 0.66:.1f}" text-anchor="middle" fill="{txt_col}" '
                f'font-family="Segoe UI, Inter, Arial, sans-serif" font-size="11.5" font-weight="600">{cell_txt}</text>'
            )

    legend_y = height - 26
    legend_items = (
        [("Absent (0)", _cell_colors(0, mode, theme)[0]), ("Present (≥1)", _cell_colors(1, mode, theme)[0])]
        if mode == "presence"
        else [
            ("0", _cell_colors(0, mode, theme)[0]),
            ("1 copy", _cell_colors(1, mode, theme)[0]),
            ("2 copies", _cell_colors(2, mode, theme)[0]),
            ("3+ copies", _cell_colors(3, mode, theme)[0]),
        ]
    )
    lx = left_margin
    for lbl, col in legend_items:
        parts.append(f'<rect x="{lx}" y="{legend_y}" width="14" height="14" rx="4" fill="{col}" stroke="{border}"/>')
        parts.append(
            f'<text x="{lx + 20}" y="{legend_y + 11}" fill="{muted}" '
            f'font-family="Segoe UI, Inter, Arial, sans-serif" font-size="11">{escape(lbl)}</text>'
        )
        lx += 90

    parts.append("</svg>")
    return "\n".join(parts)


CONF_BAR_COLORS = {
    "CONFIRMED": "#1F9D63",
    "HIGH_CONFIDENCE": "#58A677",
    "POSSIBLE": "#E69E3A",
    "ANNOTATION_ONLY": "#D4722C",
    "NO_MATCH": "#7A8B82",
}


def render_summary_charts_svg(
    data: HeatmapData,
    theme: str = "light",
    title: str = "Analysis Summary Charts",
) -> str:
    is_dark = theme == "dark"
    bg = "#151B18" if is_dark else "#FFFFFF"
    card_bg = "#1B231F" if is_dark else "#F6F9F7"
    fg = "#E3EBE7" if is_dark else "#1C2621"
    muted = "#8FA198" if is_dark else "#5C6C64"
    border = "#28352E" if is_dark else "#E1E9E5"
    bar_track = "#232E28" if is_dark else "#E4ECE8"
    prev_bar = "#3FA372" if is_dark else "#1F9D63"

    fams = data.family_prevalence
    conf_order = ["CONFIRMED", "HIGH_CONFIDENCE", "POSSIBLE", "ANNOTATION_ONLY"]
    conf_items = [(k, data.confidence_counts.get(k, 0)) for k in conf_order]
    max_conf = max((v for _, v in conf_items), default=1) or 1

    rows_needed = max(len(fams), len(conf_items), 4)
    width = 820
    height = 88 + rows_needed * 30 + 28
    half_w = (width - 48) // 2

    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="100%" height="100%" fill="{bg}" rx="10"/>',
        f'<text x="18" y="28" fill="{fg}" font-family="Segoe UI, Inter, Arial, sans-serif" font-size="14.5" font-weight="700">{escape(title)}</text>',
        f'<rect x="16" y="42" width="{half_w}" height="{height - 58}" rx="10" fill="{card_bg}" stroke="{border}"/>',
        f'<rect x="{32 + half_w}" y="42" width="{half_w}" height="{height - 58}" rx="10" fill="{card_bg}" stroke="{border}"/>',
        f'<text x="30" y="66" fill="{fg}" font-family="Segoe UI, Inter, Arial, sans-serif" font-size="12.5" font-weight="700">Protein Family Prevalence (Genomes)</text>',
        f'<text x="{46 + half_w}" y="66" fill="{fg}" font-family="Segoe UI, Inter, Arial, sans-serif" font-size="12.5" font-weight="700">Evidence Confidence Breakdown (Hits)</text>',
    ]

    bar_x = 132
    bar_max_w = half_w - 178
    for i, (fam, hit_g, tot_g) in enumerate(fams):
        y = 84 + i * 30
        pct = (hit_g / max(tot_g, 1)) * 100.0
        bw = max(0.0, (hit_g / max(tot_g, 1)) * bar_max_w)
        short_f = fam if len(fam) <= 13 else fam[:12] + "…"
        parts.append(f'<text x="30" y="{y + 13}" fill="{fg}" font-family="Segoe UI, Arial, sans-serif" font-size="11.5">{escape(short_f)}</text>')
        parts.append(f'<rect x="{bar_x}" y="{y + 2}" width="{bar_max_w}" height="14" rx="5" fill="{bar_track}"/>')
        if bw > 0:
            parts.append(f'<rect x="{bar_x}" y="{y + 2}" width="{bw:.1f}" height="14" rx="5" fill="{prev_bar}"/>')
        parts.append(f'<text x="{bar_x + bar_max_w + 8}" y="{y + 13}" fill="{muted}" font-family="Segoe UI, Arial, sans-serif" font-size="11">{hit_g}/{tot_g} ({pct:.0f}%)</text>')

    c_left = 46 + half_w
    c_bar_x = c_left + 126
    c_bar_max_w = half_w - 186
    for i, (tier, cnt) in enumerate(conf_items):
        y = 84 + i * 30
        bw = (cnt / max_conf) * c_bar_max_w if cnt > 0 else 0.0
        col = CONF_BAR_COLORS.get(tier, "#7A8B82")
        lbl = tier.replace("_", " ").title()
        parts.append(f'<text x="{c_left}" y="{y + 13}" fill="{fg}" font-family="Segoe UI, Arial, sans-serif" font-size="11.5">{escape(lbl)}</text>')
        parts.append(f'<rect x="{c_bar_x}" y="{y + 2}" width="{c_bar_max_w}" height="14" rx="5" fill="{bar_track}"/>')
        if bw > 0:
            parts.append(f'<rect x="{c_bar_x}" y="{y + 2}" width="{bw:.1f}" height="14" rx="5" fill="{col}"/>')
        parts.append(f'<text x="{c_bar_x + c_bar_max_w + 8}" y="{y + 13}" fill="{muted}" font-family="Segoe UI, Arial, sans-serif" font-size="11">{cnt}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def export_svg(svg_text: str, output_path: Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(svg_text, encoding="utf-8")
    return output_path
