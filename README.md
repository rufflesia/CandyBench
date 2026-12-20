<div align="center">

<img src="app/resources/icons/candy-workbench.png" alt="CandyBench - Genome Workbench icon" width="96" height="96" />

# CandyBench - Genome Workbench

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Latest Release](https://img.shields.io/github/v/release/rufflesia/CandyBench?label=Release&color=10B981)](https://github.com/rufflesia/CandyBench/releases/latest)
[![CI Tests](https://img.shields.io/github/actions/workflow/status/rufflesia/CandyBench/ci.yml?label=CI%20Tests)](https://github.com/rufflesia/CandyBench/actions/workflows/ci.yml)
[![User Guide](https://img.shields.io/badge/Docs-User%20Guide-2563EB)](docs/USER_GUIDE.md)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PySide6 / Qt](https://img.shields.io/badge/UI-PySide6%20(Qt%206)-41CD52)](https://doc.qt.io/qtforpython-6/)
[![Platforms](https://img.shields.io/badge/Platforms-Windows%20%7C%20macOS%20%7C%20Linux-64748B)](https://github.com/rufflesia/CandyBench/releases)

**CandyBench - Genome Workbench** is a cross-platform desktop bioinformatics suite for querying **NCBI Datasets v2**, managing isolated **RefSeq / GenBank / Local** bacterial genome workspaces, indexing `WP_` protein accessions and genomic coordinates, running multi-level protein family analysis (**Annotation**, **BLASTp**, **HMMER**), and exporting reproducible tables and sequence bundles—without requiring end users to configure Python, `pip`, virtual environments, or system `PATH` variables.

[Download Latest Release](https://github.com/rufflesia/CandyBench/releases/latest) · **[Read the User Guide](docs/USER_GUIDE.md)** · [Supported Formats](#supported-file-formats) · [Troubleshooting](#troubleshooting)

</div>

---

> **New to CandyBench - Genome Workbench?** Start with the **[Complete User Guide (`docs/USER_GUIDE.md`)](docs/USER_GUIDE.md)** for step-by-step instructions covering project setup, Multi-Search smart list pasting, `PspA/IM30` screening, genomic annotation inspection, and custom Table Builder exports.

---

## Download

Pre-built standalone installers, including the bundled Python runtime and core dependencies, are published on the **[GitHub Releases](https://github.com/rufflesia/CandyBench/releases/latest)** page. End users do not need to install Python or use the command line for the packaged application.

| Operating system | Architecture | Installer | Installation |
|---|---|---|---|
| **Windows 10 / 11** | 64-bit (`x64`) | [`CandyBench-*-Windows-x64-Setup.exe`](https://github.com/rufflesia/CandyBench/releases/latest) | Run the installer. Administrator rights are not required; the Setup Wizard launches after installation. |
| **macOS** | Apple Silicon (`arm64`) | [`CandyBench-*-macOS-AppleSilicon-arm64.dmg`](https://github.com/rufflesia/CandyBench/releases/latest) | Open the `.dmg` and drag `CandyBench.app` into `Applications`. |
| **macOS** | Intel (`x64`) | [`CandyBench-*-macOS-Intel-x64.dmg`](https://github.com/rufflesia/CandyBench/releases/latest) | Open the `.dmg` and drag `CandyBench.app` into `Applications`. |
| **Linux (Ubuntu / Debian)** | `amd64` | [`CandyBench-*-Linux-amd64.deb`](https://github.com/rufflesia/CandyBench/releases/latest) | Install through the software manager or run `sudo apt install ./CandyBench-*.deb`. |
| **Linux** | `x64` | [`CandyBench-*-Linux-x64.AppImage`](https://github.com/rufflesia/CandyBench/releases/latest) | Make the file executable (`chmod +x`) and launch it. |

> [View all releases and checksums](https://github.com/rufflesia/CandyBench/releases)

---

## Screenshots

<!-- Add the screenshots to docs/screenshots/ using the filenames below. -->

### 1. Project Launcher and Project Showcase

*Select an existing study or create an isolated project workspace. Review project metadata, versioned exports, and reproducibility manifests.*

![Project Launcher screenshot](docs/screenshots/01_project_launcher.png)

### 2. Smart Search, Multi-Search, and Mini Datasets DSL IDE

*Automatically detects accessions (`GCF_`, `GCA_`, `CP...` nucleotide IDs, `WP_`, `PRJNA`, TaxID), organism names, and protein names. Supports raw list pasting with a Global Protein Filter, non-destructive `Tab`-acceptable typo and synonym hints, CSV/Excel query conversion, and a syntax-highlighted Datasets query IDE.*

![Smart Search and Mini IDE screenshot](docs/screenshots/02_search_and_ide.png)

### 3. Database-Isolated Files Workspace and Inspector

*Separates RefSeq, GenBank, and Local imports. Displays fast virtual protein tables, clickable confidence tags, bounded FASTA previews, `seq-report`, `GFF3` features, locus tag / gene type / orientation / genomic location details, nearby operon context (±2 genes), and `WP_` coding DNA downloads.*

![Files Workspace and Inspector screenshot](docs/screenshots/03_files_inspector.png)

### 4. Dynamic Table Builder and Reports

*Adapts between Detail Rows and Genome Matrix layouts, lets users toggle genome metadata and protein/genomic columns (`Locus Tag`, `Gene Type`, `Orientation`, `Genomic Location`, `Length (aa)`, scores), and exports `.fasta`, `.csv` (UTF-8-SIG), and formatted `.xlsx` files.*

![Table Builder screenshot](docs/screenshots/04_table_builder.png)

### 5. Guided Setup Wizard

*Configures user storage and can download and SHA-256-verify official NCBI Datasets CLI, BLAST+, and HMMER binaries, with an NCBI REST API fallback.*

![Setup Wizard screenshot](docs/screenshots/05_setup_wizard.png)

---

## Application Workflow and Key Features

On launch, the application opens the **Project Launcher**, where users can create a new project or open an existing one. After selecting a project, the main workspace provides the following top-bar navigation (detailed in the **[User Guide](docs/USER_GUIDE.md)**):

`Project` · `Search` · `Files` · `Downloads` · `Logs` · `Settings` · `Table Builder` (opened from `Files`)

| Section | Core capabilities |
|---|---|
| **Project** | Displays creator, creation date, disk footprint, export version (`v1`, `v2`, etc.), and study notes. Exports selected genomes as versioned ZIP archives or unzipped folders in `.fasta`, `.faa`, `.fna`, `.gff3`, `.gbff`, `.txt`, or original format. Supports optional phylogeny-ready FASTA headers (`>ID\|Accession\|Organism\|Name`) and automatically writes `analysis_manifest.json`. |
| **Search** | Provides **Smart Search** with automatic genome/nucleotide/protein detection, RefSeq/GenBank filtering, and live non-destructive typo and synonym hints (`Tab` to accept, e.g. `pspp` → `PspA / PspC?`). Includes dedicated **Protein Search**, **Multi-Search** with Smart List extraction (`GCA_`/`GCF_`, `CP...` chromosome accessions auto-resolved via `nuccore → assembly`), a **Global Protein Filter** (supporting `/` OR-terms such as `pspA/im30`), a CSV/Excel-to-query converter, Paired RefSeq / assembly status indicators, Failed Keys reporting with **Retry Failed Keys** and automatic timeout/429 rescheduling, full >20 accession batch pagination, JSON and download-summary inspection, and a collapsible **Mini Datasets Query IDE**. |
| **Files** | Three-pane workspace with **All**, **RefSeq**, **GenBank**, and **Local** database views: genome list, virtual `QTableView` linked protein list, and Smart Inspector. Includes **Add Existing Files** validation, format-specific NCBI downloads, inline **Find Protein**, clickable confidence tags (with `HYP` hypothetical recovery indicators), bounded 250–300 line code previews, `seq-report`, `GFF3` features, full genomic metadata (`Length (aa)`, `Locus Tag`, `Gene Type`, `Orientation`, `Genomic Location`), ±2 neighboring gene (operon) context, **Analyze**, and **Create Table**. |
| **Table Builder** | Switches between `Auto`, `Protein Detail Rows` (1 row per hit), and `Genome Matrix` (1 row per genome) layouts. Supports toggleable genome columns (`NCBI ID`, `Database`, `Organism`, `TaxID`, `Level`, `Size`, `Access Date`) and protein/genomic columns (`Family`, `Protein Name`, `WP_`, `Gene`, `Locus Tag`, `Gene Type`, `Orientation`, `Genomic Location`, `Length (aa)`, `Hypothetical`, `Method`, `Confidence`, `BLAST/HMM Scores`). Supports `WP_`, Name, Both, Present/Absent, and `Copies` + `/`-separated `WP_` layouts. Exports to **`.fasta`**, **`.csv`**, and **`.xlsx`**. Includes A–Z / Z–A / Accession sorting across genome lists, tables, exports, and heatmaps, interactive row filtering, column sorting, cell/row/column copy, collapsible options panel, and a **Heatmap & Summary Charts** tab (Copy Number / Presence-Absence heatmap + prevalence & confidence charts exportable as **SVG** and **300 DPI PNG**). |
| **Downloads** | Two-pane registry separating genome and `WP_` protein downloads from project exports. Tracks relative and absolute paths, provides **Show in Folder**, detects moved or missing files, and supports **Retry Failed** parallel downloads, live KB/MB remaining transfer progress, and recovery through **Locate File...**. |
| **Logs** | Auto-pruning SQLite and rotating-file log viewer with built-in diagnostics explaining common API and network errors (`HTTP 429`, SSL/proxy issues, timeouts, empty HTTP 200 responses, missing `protein.faa`). |
| **Settings** | Configures the NCBI API key, contact email, default database, download engine (`Automatic / CLI / API`), BLASTp/HMMER thresholds, HTTP timeout, log retention limit, theme (`Dark / Light`), Parallel Downloads (`1–6`), automatic GitHub Release update notifications (`Check Updates`), Setup Wizard, and CLI Tool Manager. |

**Keyboard shortcuts:** `Ctrl+K` — focus Search · `Ctrl+F` — find a protein in Files · `Ctrl+E` — quick project export · `Tab` — accept ghost-text protein suggestion

---

## Supported File Formats

CandyBench - Genome Workbench validates every local file before import (`Files → Add Existing Files`) based on its format, header structure, and sequence alphabet. Not all formats are imported directly into the workspace—some serve specifically as sequence/domain analysis inputs or export targets.

| Format | Primary Purpose | Direct Local Import (`Add Existing Files`) | Analysis / Reference Input | Export Supported |
|---|---|---|---|---|
| **`.fasta` / `.fa`** *(incl. `.gz`)* | Nucleotide or protein sequences (auto-detected by sequence alphabet) | **Yes** — Imported under `Local`. Automatically indexes proteins & `WP_` IDs if amino-acid characters are detected; otherwise stored as genomic DNA. | **Yes** — Accepted as a reference protein FASTA for `BLASTp` (`Files → Analyze`). | **Yes** (`Project` & `Table Builder`) |
| **`.fna`** *(incl. `.gz`)* | Genomic, CDS, or RNA nucleotide sequences | **Yes** — Imported under `Local` for preview and export. *(Does not index proteins; protein analysis requires a protein FASTA.)* | **No** *(not used as a `BLASTp` protein reference)* | **Yes** (`Project` Export) |
| **`.faa`** *(incl. `.gz`)* | Protein amino-acid sequences | **Yes** — Imported under `Local` and automatically parsed into SQLite (`proteins` + `WP_` accessions) for immediate analysis. | **Yes** — Accepted as a reference protein FASTA for `BLASTp` (`Files → Analyze`). | **Yes** (`Project` & `Table Builder`) |
| **`.gbff` / `.gbk` / `.gb`** *(incl. `.gz`)* | GenBank flat-file genome annotations & sequences | **Yes** — Validated for `LOCUS` headers and stored under `Local` for code preview and export. *(Proteins are not auto-extracted from `.gbff` during local import.)* | **No** | **Yes** (`Project` Export) |
| **`.gff3` / `.gff`** *(incl. `.gz`)* | Genome feature annotations (genes, CDS, rRNA, tRNA) | **Yes** — Validated for `##gff-version` / 9-column tab records and stored under `Local` for feature browsing, genomic coordinates enrichment, and ±2 neighboring gene (operon) context. | **No** | **Yes** (`Project` Export) |
| **`.hmm`** | HMMER profile hidden Markov models | **No** — Not importable as a genome/local file. | **Yes** — Used exclusively as a **Level C** domain profile input for local `hmmsearch` (`Files → Analyze`). | **No** |

*Additional auxiliary formats:*
- **`.jsonl` / `.json`:** Parsed automatically for NCBI `sequence_report.jsonl` (`seq-report` tab) and accepted as `seq_report` metadata.
- **`.txt`:** Imported as FASTA only if the first non-empty line starts with `>`; also available as a plain-text export format in `Project`.
- **`.csv` / `.xlsx` / `.xls`:** Imported in `Search → Multi-Search & CSV/Excel` (converted into Multi-Search queries) and exported from `Table Builder`.

---

## Scientific Analysis & Interpreting Results

> The confidence levels represent computational evidence tiers based on annotation matching, sequence homology, and conserved domain detection. They should not be interpreted as experimental confirmation of biological function.
>
> Analysis outcomes depend on the quality of genome annotations, reference FASTA sequences, HMM profiles, and user-configured detection thresholds.
>
> Experimental validation may still be necessary to establish the biological function of a predicted protein.

### Three-Level Evidence Engine

1. **Level A — Annotation and Synonym Search:** Matches protein names, gene symbols, `/` OR-separated queries (e.g., `pspA/im30`), and curated or project synonyms against indexed `protein.faa` headers. Always labeled `ANNOTATION_ONLY`.
2. **Level B — Local BLASTp Homology:** Runs local `makeblastdb` and `blastp` against user-supplied reference protein FASTA files using configurable E-value, identity, and coverage thresholds.
3. **Level C — Local HMMER Domain Search:** Runs local `hmmsearch` against `.hmm` profiles to identify conserved functional domains.

### Default Detection Thresholds

Default thresholds are configurable in **`Settings`** and recorded per protein family in each project's `analysis_manifest.json`:

| Engine | Parameter | Default Value | High-Confidence Promotion Rule |
|---|---|---|---|
| **Local `BLASTp`** | E-value threshold | `1e-5` | Promoted to `HIGH_CONFIDENCE` when Identity ≥ `70.0%`, Coverage ≥ `75.0%`, and E-value ≤ `1e-20` |
| **Local `BLASTp`** | Min Identity | `40.0%` | Hits meeting configured thresholds without promotion are labeled `POSSIBLE` |
| **Local `BLASTp`** | Min Coverage | `60.0%` | Computed against `min(query_length, subject_length)` |
| **Local `HMMER`** | E-value threshold | `1e-5` | Promoted to `HIGH_CONFIDENCE` when E-value ≤ `1e-10`; otherwise `POSSIBLE` |

### Computational Evidence Synthesis Tiers

- **`CONFIRMED`:** Supported by both `BLASTp` + `HMMER`, or by high-stringency `BLASTp` + annotation match.
- **`HIGH_CONFIDENCE`:** High-stringency `BLASTp`, strong `HMMER` (`E ≤ 10⁻¹⁰`), `BLASTp` + annotation, or `HMMER` + annotation.
- **`POSSIBLE`:** Meets user-configured `BLASTp` or `HMMER` thresholds without secondary corroboration.
- **`ANNOTATION_ONLY`:** Matched solely by protein name, gene symbol, or synonym text; never promoted to `CONFIRMED` without sequence or domain evidence.
- **`HYP` (`Hypothetical`) Tag:** Highlights proteins annotated as `hypothetical protein` in NCBI that were nonetheless recovered via sequence or domain homology.
- **`NO_MATCH` / `ANALYSIS_FAILED`:** Recorded per assembly without stopping analysis of the remaining genomes.

---

## Online vs. Offline Capabilities

| Feature | Internet Required | Notes |
|---|---|---|
| **NCBI genome & protein search** (`Search`, Mini Datasets IDE) | **Yes** | Identical queries are cached locally in SQLite for 15 minutes (`query_cache_ttl_minutes`). |
| **NCBI genome & `WP_` downloads** | **Yes** | Required for downloading genome packages, `protein.faa`, `WP_` coding DNA, and online `annotation_report` metadata via NCBI Datasets v2 / E-utilities. |
| **Local genome / file import** (`Files → Add Existing Files`) | **No** | Validates and indexes local `.faa`, `.fna`, `.fasta`, `.gff3`, and `.gbff` files completely offline. |
| **Annotation search on indexed genomes** | **No** | Works offline for any genome whose `protein.faa` is already downloaded/indexed (uncheck auto-download in `Analyze`). Local `GFF3` files enrich coordinates offline. |
| **Local `BLASTp` analysis** | **No\*** | Runs locally against indexed `protein.faa` files. |
| **Local `HMMER` analysis** | **No\*** | Runs locally against indexed `protein.faa` files. |
| **Project management & SQLite backup** | **No** | Creating, switching, inspecting, and backing up projects work entirely offline. |
| **Table Builder & CSV / Excel / FASTA / ZIP export** | **No** | Generates custom tables, `analysis_manifest.json`, and sequence exports from local workspace data. |

*\*Local `BLASTp` and `HMMER` require `BLAST+` (`blastp` / `makeblastdb`) or `HMMER` (`hmmsearch`) to be pre-installed (via `Settings → Manage CLI Tools...` or the `Setup Wizard`), target genomes to have local `protein.faa` files, and the required reference `.faa` or `.hmm` files to exist locally. On Windows, if HMMER is installed inside WSL2 (`sudo apt install hmmer`), the built-in **WSL2 HMMER Bridge** detects and runs `hmmsearch` automatically.*

---

## Data Storage, Portability & Backup

### Default Workspace & Configuration Locations

All application data is stored in standard user-writable directories (no administrator privileges required):

| Platform | Default Workspace Directory (`data_dir`) | Configuration Directory (`config.json`) |
|---|---|---|
| **Windows** | `%LOCALAPPDATA%\CandyBench` | `%APPDATA%\CandyBench` |
| **macOS** | `~/Library/Application Support/CandyBench` | `~/Library/Preferences/CandyBench` |
| **Linux** | `$XDG_DATA_HOME/candybench` *(default `~/.local/share/candybench`)* | `$XDG_CONFIG_HOME/candybench` *(default `~/.config/candybench`)* |

Inside the workspace directory, the application maintains: `candybench.sqlite3` (WAL-mode SQLite database), `downloads/` (genomes and `WP_` files organized per project), `tools/` (installed CLI binaries), `backups/` (SQLite snapshots), `logs/` (rotating log files), and `reports/` (default export folder).

### Storage Management, Portability & Security

- **Changing directories:** Change the entire **Workspace & Storage Folder** (`data_dir`, `downloads/`, `tools/`, `candybench.sqlite3`, `backups/`, `reports/`) during the **Setup Wizard** (accessible anytime via **`Settings → Setup Wizard`**), or change the **Downloads Folder** directly in **`Settings`**.
- **Moving projects to another computer:**
  - **Reproducible Sequence & Metadata Bundle (`Project` tab):** Use **`Export Files as ZIP`** (or **`Export Files`**) to create versioned packages (`{ProjectName}_v{N}.zip`) in your chosen format, optionally with phylogeny-ready FASTA headers. Every export automatically includes **`analysis_manifest.json`** capturing the app version, project creator, export version, NCBI access dates, assembly accessions, and protein family thresholds.
  - **Full Workspace Transfer:** Use **`Project → Backup DB`** to create a consistent SQLite backup in `backups/`, then copy `candybench.sqlite3` together with the `downloads/` folder to the target machine. The `Downloads` registry stores relative paths alongside absolute paths and offers **`Locate File...`** if folders are relocated.
- **Uninstallation behavior:** Uninstalling the application (Windows Settings / Inno Setup uninstaller, removing the macOS `.app`, or removing the Linux `.deb`/`.AppImage`) **does not delete** your projects, downloaded genomes, SQLite database, or settings. Remove the workspace and configuration directories manually if you want a full cleanup.
- **NCBI API Key storage:** Saved securely using the operating system credential store via `keyring` (Windows Credential Manager, macOS Keychain, or Linux Secret Service). If no system keyring backend is available, it falls back to an owner-only (`0600`) `.secrets.json` file in the configuration directory. The `NCBI_API_KEY` environment variable is also supported as a fallback.

---

## Troubleshooting

The built-in **`Logs`** tab automatically diagnoses common API, network, and local file errors with suggested fixes.

| Problem | Possible Cause | Suggested Solution |
|---|---|---|
| **`HTTP 429` / Rate Limit** | NCBI request rate limit exceeded (~3–5 req/s without an API key). | Open **`Settings`**, add a free **NCBI API Key** (raises the limit to 10 req/s), or wait a few seconds and retry. |
| **SSL / TLS Certificate Error** | Antivirus HTTPS scanning, corporate proxy, or clock skew interfering with TLS verification. | The app automatically falls back to the native OS certificate store. If it persists, check system date/time, proxy settings, and firewall access to `api.ncbi.nlm.nih.gov` and `eutils.ncbi.nlm.nih.gov`. |
| **Connection Error / Timeout** | Network outage, DNS failure, or large genome download exceeding timeout. | Verify internet connectivity and increase **`HTTP Timeout (sec)`** in **`Settings`** (e.g., to `120` seconds). |
| **Empty `200` / Record Not Found** | Accession, organism name, or protein ID does not exist in the selected database. | Verify spelling, check **`RefSeq` (`GCF_`) vs. `GenBank` (`GCA_`)** selection, and confirm accession version suffixes (`.1` / `.2`). |
| **`protein.faa` / No Indexed Proteins Found** | Unannotated GenBank (`GCA_`) assemblies often lack a protein FASTA file on NCBI. | Select the paired **`RefSeq` (`GCF_`)** assembly, enable **`Annotated (has proteins)`** in **`Search`**, or keep auto-download enabled in **`Files → Analyze`**. |
| **`BLASTp` Unavailable** | Local `BLAST+` (`blastp` / `makeblastdb`) is not installed, or no reference `.faa` was selected. | Open **`Settings → Manage CLI Tools...`** (or **`Setup Wizard`**) to install `BLAST+`, and select a reference protein FASTA in **`Files → Analyze`**. |
| **`HMMER` Unavailable** | Local `HMMER` (`hmmsearch`) is not installed, or no `.hmm` profile was selected. | Open **`Settings → Manage CLI Tools...`** to install `HMMER` (native on Linux/macOS; on Windows use WSL2/Conda or Levels A & B), and select a `.hmm` profile in **`Files → Analyze`**. |
| **Moved / Missing Downloaded Files** | Downloaded folders or exported ZIP archives were moved or renamed on disk. | Open the **`Downloads`** tab and click **`Locate File...`** on the marked row to relink the new path. |
| **File Locked (`PermissionError` / `WinError 32`)** | Excel, a text editor, or an antivirus scanner is holding the target file open. | Close any application using the file and retry the export or operation. |
| **SHA256 Checksum Mismatch** | Corrupted or incomplete binary/archive download. | Corrupted downloads are automatically rolled back and removed; retry on a stable connection. |

---

## Architecture and Project Structure

The codebase uses a five-layer architecture separating the PySide6 presentation layer from application coordination, bioinformatics engines, and storage. Network and compute tasks run outside the GUI thread through a `Qt.QueuedConnection` main-thread bridge (`qt_worker.py`).

```text
CandyBench/
├── app/
│   ├── main.py                         # Application entry point
│   ├── bootstrap.py                    # Setup Wizard -> Project Launcher -> MainWindow lifecycle
│   ├── core/                           # ApplicationContext, ConfigManager + SecretStore, EventBus, TaskManager
│   ├── domain/
│   │   ├── models/entities.py          # Pydantic v2 domain models
│   │   └── services/                   # ProjectService, OrganismService, WorkflowService, ExportService
│   ├── analysis/                       # FASTA/WP_ parser, protein dictionary, query/DSL parser, BLASTp, HMMER, inspector
│   ├── reporting/                      # Excel/CSV exporters and dynamic Table Builder (+ FASTA export)
│   ├── infrastructure/
│   │   ├── database/                   # WAL SQLite schema v3, auto-migrations, repository, TTL query cache
│   │   ├── ncbi/                       # Datasets CLI and REST API v2 / E-utilities / IPG / nuccore resolver
│   │   ├── downloads/                  # Resumable HTTP Range downloader and OS TLS-store fallback
│   │   ├── tools/                      # ComponentManager, SHA-256 verification, rollback, SystemProbe
│   │   ├── filesystem/                 # Atomic I/O, SHA-256 helpers, cross-platform file reveal
│   │   └── logging/                    # Rotating logger and diagnostic error catalog
│   ├── ui/                             # PySide6 views and custom ghost-text widgets
│   └── resources/                      # Icons, dark/light QSS themes, default protein panels
├── installer/                          # Windows, macOS, and Linux installer scripts
├── scripts/                            # PyInstaller packaging scripts
├── tests/                              # Unit, integration, GUI smoke, and live NCBI tests
├── sample_data/                        # Reference FASTAs, batch CSV, and sample reports
├── docs/                               # User Guide, architecture, installation/uninstall docs, and screenshots/
└── .github/workflows/                  # Cross-platform CI and automated release workflows
```

---

## Running from Source

The packaged installers are intended for end users. To run the application from source, clone the repository and create a virtual environment:

```bash
git clone https://github.com/rufflesia/CandyBench.git
cd CandyBench

python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1

# Windows Command Prompt:
.venv\Scripts\activate.bat

# macOS / Linux:
source .venv/bin/activate

pip install -r requirements/development.txt
python -m app.main
```

---

## Testing

Run the offline unit, integration, and GUI smoke tests:

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -p "test_*.py" -v
```

Run live NCBI integration tests (requires an internet connection):

```bash
BGE_RUN_LIVE_NCBI=1 python -m unittest tests/test_live_ncbi.py -v
```

---

## Building Native Installers Locally

- **Windows (x64, requires Inno Setup 6):** `python scripts/build_windows.py`
- **macOS (Apple Silicon / Intel):** `python scripts/build_macos.py`
- **Linux (`.deb` and `.AppImage`):** `python scripts/build_linux.py`

---

## License and Third-Party Notices

- **Application source code:** Licensed under the [MIT License](LICENSE).
- **Third-party libraries:** The application uses PySide6 / Qt for Python (dynamically linked under LGPLv3), together with Biopython, Pandas, OpenPyXL, Pydantic, Requests, psutil, and keyring. Optional external tools (NCBI Datasets CLI, NCBI BLAST+, and HMMER) are downloaded on demand from their official upstream sources. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for full details.
