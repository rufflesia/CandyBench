# CandyBench - Genome Workbench — User Guide

This guide walks through every workspace screen and common bioinformatics workflow in **CandyBench - Genome Workbench** (`v0.3.5`).

---

## Table of Contents

1. [First Launch & Setup Wizard](#1-first-launch--setup-wizard)
2. [Project Launcher & Project Workspace](#2-project-launcher--project-workspace)
3. [Searching NCBI (`Search` Tab)](#3-searching-ncbi-search-tab)
4. [Managing Files & Running Protein Analysis (`Files` Tab)](#4-managing-files--running-protein-analysis-files-tab)
5. [Building Custom Tables & Exporting FASTA (`Table Builder`)](#5-building-custom-tables--exporting-fasta-table-builder)
6. [Tracking Downloads & Recovering Moved Files (`Downloads` Tab)](#6-tracking-downloads--recovering-moved-files-downloads-tab)
7. [Diagnosing Errors (`Logs` Tab) & Configuration (`Settings` Tab)](#7-diagnosing-errors-logs-tab--configuration-settings-tab)
8. [Example Workflow: Screening a 27-Strain List for `pspA/im30`](#8-example-workflow-screening-a-27-strain-list-for-pspaim30)
9. [Keyboard Shortcuts](#9-keyboard-shortcuts)

---

## 1. First Launch & Setup Wizard

When you open CandyBench - Genome Workbench for the first time, the **5-Step Setup Wizard** prepares your environment automatically (you can re-open it anytime via **`Settings → Setup Wizard`**):

1. **Welcome & Overview:** Summarizes bundled components and optional external tools.
2. **System Environment Check:** Inspects OS, CPU architecture, disk space, and network reachability to NCBI.
3. **Workspace & Storage Folder:** Choose where projects, SQLite database (`candybench.sqlite3`), downloaded genomes, backups, and reports are stored. Default locations require no administrator rights:
   - **Windows:** `%LOCALAPPDATA%\CandyBench`
   - **macOS:** `~/Library/Application Support/CandyBench`
   - **Linux:** `~/.local/share/candybench`
4. **Optional CLI Tools & NCBI API Key:**
   - **NCBI Datasets CLI** *(optional)* — Speeds up large genome downloads; if skipped, the built-in **NCBI REST API v2** engine handles all queries and downloads seamlessly.
   - **NCBI BLAST+** *(optional)* — Required only for **Level B** sequence homology searches.
   - **HMMER** *(optional; native on Linux/macOS, automatic WSL2 bridge on Windows)* — Required only for **Level C** domain searches.
   - **NCBI API Key** *(optional, free)* — Raises NCBI's rate limit from ~3–5 requests/second to 10 requests/second.
5. **Verification & Finish:** Verifies SHA-256 checksums for downloaded tools and launches the **Project Launcher**.

---

## 2. Project Launcher & Project Workspace

### Project Launcher
Every launch opens the **Project Launcher**:
- **Existing Projects (left):** Shows project name, current export version (`v1`, `v2`, …), genome count, indexed protein count, disk usage, creator, and creation date. Double-click a project or click **Open Project**.
- **New Project (right):** Enter a **Project Name**, **Created By** (defaults to your OS username), and optional **Description**, then click **Create & Open Project**.
- You can switch projects anytime without restarting by clicking **Switch Project** in the top-right corner of the main window.

### `Project` Tab (Showcase & Versioned Exports)
The **`Project`** tab summarizes your active study and exports sequence bundles:
- **Edit Notes & Backup:** Update your study notes (**Save Note**) or create an atomic SQLite snapshot (**Backup DB**).
- **Export Genomes:**
  1. Filter by database (`All Databases`, `RefSeq`, `GenBank`, `Local`) and check the genomes to export (or click **Select All**).
  2. Pick the target **Format** (`original`, `.fasta`, `.faa`, `.fna`, `.gff3`, `.gbff`, `.txt`). Incompatible conversions (such as nucleotide `.fna` → protein `.faa`) are safely skipped and reported.
  3. *(Optional)* Enable **Phylogeny-ready headers** to standardize FASTA headers as `>ID|Accession|Organism|Name` for downstream tools like MAFFT, IQ-TREE, or MEGA.
  4. Click **Export Files as ZIP** (creates `{ProjectName}_v{N}.zip`) or **Export Files** (writes an unzipped versioned folder).
  - Every export automatically includes **`analysis_manifest.json`** recording the app version, creator, NCBI access timestamps, assembly accessions, and protein family thresholds, and is logged in the **`Downloads`** tab.

---

## 3. Searching NCBI (`Search` Tab)

The **`Search`** tab offers four complementary ways to query NCBI Datasets v2 and E-utilities:

### A. Smart Search
- Enter an organism name (`Escherichia coli`), assembly accession (`GCF_000006885.1` / `GCA_000005845.2`), GenBank chromosome accession (`CP015438.1`), BioProject (`PRJNA57779`), BioSample (`SAMN...`), TaxID (`562`), or protein/gene name (`rpoB`, `WP_000419283.1`).
- **Auto Detect** identifies the query type automatically. If a short gene name is detected as a protein, a quick link lets you flip it to an organism search.
- Choose **Database** (`RefSeq` or `GenBank`) and apply quick filters: **Complete Genome only**, **Reference only**, and **Annotated (has proteins)**.
- **Non-Destructive Ghost-Text Hints:** When typing protein/gene names, subtle hints appear below the input for typos, capitalization, or shared aliases (for example, `pspp — PspA / PspC? [Tab]` or `cbpA — also known as: PspC, SpsA`). Your typed text is never altered automatically—press **`Tab`** only if you want to accept the suggestion.

### B. Dedicated Protein Search
- Switch to the **Protein Search** sub-tab to search NCBI's Protein database directly by `WP_` accession or bacterial protein name.

### C. Multi-Search & CSV/Excel Converter
- Paste multiple accessions, organism names, or raw strain tables into the **Multi-Search** box.
- **Smart List Extraction:** Numbered rows, parentheses, strain codes, superscripts (`ᵀ`), and trailing notes are parsed automatically to extract `GCA_`/`GCF_` accessions, `CP...`/`NC_`/`NZ_` nucleotide accessions (automatically resolved to their parent genome assemblies via `nuccore → assembly`), and `PRJNA`/`SAMN` identifiers.
- **Global Protein Filter:** Enter one or more protein queries (e.g., `pspA/im30` or `rpoB gyrA`) in the **Global Protein Filter** bar to apply them across every genome in the list—or append `protein: pspA spf2 "surface protein A"` on individual lines.
- **Convert CSV / Excel → Query:** Click this button to convert any `.csv` or `.xlsx` spreadsheet with organism/accession/protein columns directly into Multi-Search syntax for review before querying.
- **Failed Keys Tab:** Any accession or line that returns an empty HTTP 200 response or network error is listed with its line number and reason without stopping valid entries.

### D. Collapsible Mini Datasets Query IDE
Click **▸ Mini Datasets Query IDE (Code Mode)** to run NCBI Datasets CLI-style queries safely (parsed in-app without invoking an OS shell):

```text
summary genome taxon "Streptococcus pneumoniae" --assembly-source RefSeq --assembly-level complete --annotated --limit 15
summary genome accession GCF_000006885.1 GCF_000005845.2
annotation accession GCF_000006885.1
download gene accession WP_000419283.1
```

### Reviewing & Adding Results to Files
- Inspect **Paired RefSeq** and **Status** (`current` / `suppressed`) columns in the results table.
- Select a row and click **Expand / Inspect** to view the complete JSON report plus a pre-download size and `protein.faa` availability check (`download_summary`).
- Check the desired rows and click **OK — Add to Files**. After confirmation, the genomes are added to the **`Files`** tab (and if proteins were queued in Multi-Search, analysis starts automatically).

---

## 4. Managing Files & Running Protein Analysis (`Files` Tab)

The **`Files`** tab is a three-pane, database-isolated workspace:

1. **Database Selector (`RefSeq` / `GenBank` / `Local`):** Keeps records from different sources strictly separated.
2. **Left Pane — Genomes:** Lists all genomes in the active database. Check one or more genomes (or **All**) for batch analysis, table building, or removal.
3. **Middle Pane — Linked Proteins:** Instantly displays all indexed proteins for the selected genome using a virtual table view (smooth even with 5,000+ proteins). Matched proteins appear at the top; use the filter box or **Matched only** checkbox to narrow down results.
4. **Right Pane — Smart Inspector:**
   - **Genome View:** Shows official name, database-specific accession, TaxID, assembly level, size, access date, format download checkboxes (`Genome`, `Protein`, `CDS`, `RNA`, `GFF3`, `GBFF`), clickable confidence-colored protein tags, bounded **Code Preview** (with **+300 Lines** pagination), **`seq-report`**, and **`GFF3 / CDS / RNA`** feature tables.
   - **Protein View:** Click any protein row or colored tag to inspect its `WP_` accession, **Hypothetical** status badge, **Locus Tag**, **Gene Type**, **Orientation (`+`/`-`)**, **Genomic Location** (`contig:start..end`), **Length (aa)**, 4-step computational evidence summary, **±2 neighboring genes (operon context)** from `GFF3`, sequence preview, and one-click **Download WP_ Protein & Coding DNA (`.faa` + `.fna`)**.

### Importing Local Files (`Add Existing Files`)
Click **Add Existing Files** to validate and import local `.faa`, `.fna`, `.fasta`, `.fa`, `.gff3`, `.gbff` (including `.gz`) files into the **`Local`** database:
- Protein FASTA files (`.faa` or amino-acid `.fasta`) are automatically indexed into SQLite so you can analyze them offline immediately.
- Invalid or empty files are rejected with an explanation.

### Running Multi-Level Protein Analysis (`Analyze` & `Find Protein`)
- **Quick single-genome search:** Click **Find Protein** inside the Genome Inspector, type a protein name (with live `Tab` suggestions), and press `Enter`.
- **Full multi-genome analysis:** Check target genomes and click **Analyze**:
  1. Enter protein/gene names separated by commas or newlines (use `/` for OR-queries like `pspA/im30`, or `Name: syn1, syn2` for custom synonyms), pick a preset, or check previously saved project families.
  2. Choose evidence levels:
     - **Level A (Annotation & Synonym Search):** Fast, requires no external binaries, labeled `ANNOTATION_ONLY`.
     - **Level B (Local BLASTp):** Browse for a reference protein FASTA (`.faa`).
     - **Level C (Local HMMER):** Browse for a `.hmm` profile.
  3. Keep **Auto-download missing protein FASTA from NCBI** checked if target genomes haven't been downloaded yet (automatically prefers the paired RefSeq `GCF_` record when a GenBank `GCA_` lacks `protein.faa`).
  4. Click **Analyze**. Local `GFF3` files and NCBI `annotation_report` automatically enrich matched proteins with `Locus Tag`, `Gene Type`, `Orientation`, and `Genomic Location`.

---

## 5. Building Custom Tables & Exporting FASTA (`Table Builder`)

Click **Create Table** in the **`Files`** tab to open the dynamic **`Table Builder`**:

1. **Select Genomes:** Check one, several, or all genomes.
2. **Genome Metadata Columns:** Toggle `NCBI ID / Accession`, `Database`, `Organism Name`, `Taxonomy ID`, `Assembly Level`, `Genome Size`, and `Access Date`.
3. **Protein Families:** Check which analyzed protein families to include.
4. **Protein & Genomic Columns:** Independently toggle `Protein Family`, `Protein Name`, `WP_ Accession`, `Gene`, `Locus Tag`, `Gene Type`, `Orientation (+/-)`, `Genomic Location`, `Length (aa)`, `Hypothetical`, `Method`, `Confidence`, and `BLAST / HMM Scores (Id%, Cov%, E)`.
5. **Layout & Value Format:**
   - **Table Layout:** `Auto` (1 genome → detail rows; multiple genomes → genome matrix), `Protein Detail Rows (1 Row per Hit)`, or `Genome Matrix (1 Row per Genome)`.
   - **Matrix Cell Value:** `WP_ Accession`, `Protein Name`, `Both (Name [WP_])`, or `Present / Absent`.
   - **Multi-Protein Layout:** `Separate Columns per Protein` or `Copies + '/' Separated WP_ IDs`.
6. **Table Controls & Visuals:** Sort by clicking headers, filter rows live, double-click any cell or right-click to copy, click **Hide Options** for a wider table view, or switch to the **Heatmap & Summary Charts** tab to export publication-ready **SVG** and **300 DPI PNG** figures.
7. **Export:** Click **Export FASTA (`.fasta`)**, **Export CSV** (`UTF-8-SIG`), or **Export Excel (`.xlsx`)**. FASTA headers automatically incorporate the metadata fields you enabled (`NCBI ID`, `Organism`, `Family`, `Gene`, `Locus Tag`, `Genomic Location`, `Orientation`, `Confidence`).

---

## 6. Tracking Downloads & Recovering Moved Files (`Downloads` Tab)

The **`Downloads`** tab lists all local artifacts in two clean tables without slow previews:
- **Top Pane:** Downloaded genome packages, format bundles, and `WP_` protein + coding DNA folders.
- **Bottom Pane:** Project ZIP archives and unzipped folder exports.

Click **Retry Failed** to re-run failed downloads in parallel with live KB/MB remaining transfer progress. If you move or rename a folder on disk, its status changes to **`Moved`** and the action link switches from **Show in Folder** to **Locate File...** so you can relink the new path without re-downloading.

---

## 7. Diagnosing Errors (`Logs` Tab) & Configuration (`Settings` Tab)

### `Logs` Tab
- Records searches, downloads, exports, warnings, and errors, auto-pruning to the configured maximum (default: 2,000 entries; rotating log files 5 MB × 5 on disk).
- Filter by severity (`ALL`, `ERROR`, `WARNING`, `INFO`) or search text.
- Click any error row to inspect the **Explanation** and **Suggested Action** panel at the bottom, or click **Open Log Folder** to view raw log files.

### `Settings` Tab
- **NCBI & Defaults:** Set your optional **NCBI API Key** (stored in OS keyring or `0600` `.secrets.json`), **NCBI Contact Email**, **Default Database** (`RefSeq` / `GenBank`), and **Download Engine** (`automatic`, `cli`, `api`).
- **Analysis Thresholds:** Configure default BLASTp E-value (`1e-5`), Min Identity (`40%`), Min Coverage (`60%`), and HMMER E-value (`1e-5`).
- **Workspace & Appearance:** Adjust **Downloads Folder**, **HTTP Timeout**, **Max Stored Log Entries**, and **Theme** (`dark` / `light`).
- **Setup Wizard & Manage CLI Tools...:** Re-run setup or install/verify NCBI Datasets CLI, BLAST+, and HMMER anytime.

---

## 8. Example Workflow: Screening a 27-Strain List for `pspA/im30`

Suppose you have a mixed strain list containing row numbers, strain names, `(GCA_...)` accessions, and a GenBank chromosome accession (`CP015438.1`):

1. Open your project and go to **`Search → Multi-Search & CSV/Excel`**.
2. In **Global Protein Filter**, type `pspA/im30` *(automatically expands to `PspA/IM30`, `IM30`, `phage shock protein A`, `Vipp1`, `LiaH` without mixing in pneumococcal surface protein A)*.
3. Paste the entire raw 27-line list directly into the Multi-Search box and click **Run Multi-Search**.
   - All `GCA_` accessions are batch-fetched via NCBI Datasets v2 `POST /genome/dataset_report`.
   - `CP015438.1` is automatically resolved to its genome assembly via E-utilities `nuccore → assembly`.
   - Check **Paired RefSeq** and **Status** columns to review current vs. updated/suppressed records.
4. Click **OK — Add to Files** and confirm. The app registers the genomes, fetches protein FASTAs (falling back to paired RefSeq `GCF_` when a `GCA_` has no `protein.faa`), runs the `pspA/im30` search, and enriches hits with `Locus Tag`, `Gene Type`, `Orientation`, and `Genomic Location`.
5. In **`Files`**, click **Create Table**, toggle your desired columns (`NCBI ID`, `Organism`, `WP_ Accession`, `Locus Tag`, `Gene Type`, `Orientation`, `Genomic Location`, `Length (aa)`), switch between **Detail Rows** or **Genome Matrix (`Copies + '/' WP_ IDs`)**, and export as **Excel (`.xlsx`)**, **CSV**, or **FASTA (`.fasta`)**.

---

## 9. Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+K` | Switch to **Search** and focus the search input |
| `Ctrl+F` | Switch to **Files** and open inline **Find Protein** |
| `Ctrl+E` | Switch to **Project** and trigger quick **Export Files as ZIP** |
| `Tab` | Accept the active ghost-text protein suggestion (in Search, Multi-Search, Find Protein, and Analyze) |
