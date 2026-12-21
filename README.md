# OPP - Omni Pre-Processor

Omni Localization Suite — OPP is **Step 1** (extract) of the OPP → OL → ORF pipeline:

```
┌────────────────────────────────────────────────────────────────────────┐
│                     OMNI LOCALIZATION SUITE                             │
│                                                                        │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐               │
│  │     OPP     │───▶│     OL      │───▶│     ORF      │               │
│  │  (提取)     │    │   (翻译)    │    │   (回写)    │               │
│  └─────────────┘    └─────────────┘    └─────────────┘               │
│                                                                        │
│  Step 1: OPP        Step 2: OL            Step 3: ORF                  │
│  Extract →          Translate →           Backfill →                  │
│  MD + XLIFF +       MD + XLIFF            DOCX/PPTX                   │
│  skeleton.zip                                                    │
└────────────────────────────────────────────────────────────────────────┘
```

[![PyPI version](https://img.shields.io/pypi/v/omni-pre-processor.svg)](https://pypi.org/project/omni-pre-processor/)
[![Python versions](https://img.shields.io/pypi/pyversions/omni-pre-processor.svg)](https://pypi.org/project/omni-pre-processor/)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Downloads](https://img.shields.io/pypi/dm/omni-pre-processor.svg)](https://pypi.org/project/omni-pre-processor/)
[![Test status](https://github.com/1StepMore/Omni_Pre_Processor/actions/workflows/ci.yml/badge.svg)](https://github.com/1StepMore/Omni_Pre_Processor/actions/workflows/ci.yml)

Document content extraction for DOCX, PPTX, PDF, XLSX, CSV, JSON, XML, HTML, EPUB, EML, MSG, and Image (OCR).

## Features

- **Multi-format extraction** - 16 input formats: DOCX, PPTX, PDF, XLSX, CSV, JSON, XML, HTML, EPUB, EML, MSG, Image/OCR, Audio, Video, IPYNB, YouTube URL
- **Inline formatting tracking** - Bold, italic, underline, strikethrough preserved in XLIFF as `<bx>`/`<ex>` tags for downstream formatting restoration
- **Image OCR** - Tesseract and RapidOCR with graceful fallback
- **Email extraction** - EML (RFC 822) and MSG (Outlook) with attachment recursion
- **Audio/Video transcription** - Whisper-based ASR
- **Format auto-detection** - Magic bytes detection (extension not required)
- **Resource management** - MD5 deduplication, UUID naming for images
- **Floating image extraction** - Distinguishes `wp:anchor` (floating) from `wp:inline` drawings and carries `wp:positionH`/`wp:positionV` offsets in EMU units through `images.json` for downstream ORF reinjection
- **Pipeline orchestrator** - detect → extract → manage → report
- **CLI interface** - Full command-line with batch support
- **Output formats** - Markdown and XLIFF 1.2/2.0
- **Manifest metadata** - JSON manifest with source info, extraction stats, and image data
- **Skeleton preservation** - Original ZIP structure preserved for downstream XLIFF backfill (DOCX/PPTX/EPUB; HTML and XLSX synthesise theirs — see [skeleton.zip](#skeletozip))

## Platform support

**Tested: Windows 11 and Linux (Ubuntu 24.04, x86_64).** Every release check runs
the full lifecycle on both — install → CLI → a real artifact → the test suite.

**macOS: not tested.** We have no macOS machine, so nothing here has been verified
on it. It is likely close to Linux (POSIX userland, system tzdata, no `chcp`), but
the differences below are unmeasured — treat any macOS run as **unverified** and
please open an issue with `uname -a` + the command + the output:

| area | macOS vs Linux |
|:--|:--|
| userland | BSD `sed -i ''`, `awk`, `date -r` differ from GNU |
| `timeout` | not shipped; needs `brew install coreutils` (then `gtimeout`) |
| filesystem | APFS default is **case-insensitive** (Linux is case-sensitive) |
| process model | `multiprocessing` defaults to `spawn` (Linux uses `fork`) |
| python | usually Homebrew's `/opt/homebrew/bin/python3`; `/usr/bin/python3` is a stub |
| accelerators | Apple Silicon has no CUDA (torch uses MPS; some steps are CPU-only) |

## Prerequisites

- **Python >= 3.13** — required by all Omni Suite components (OPP, OL, ORF).
  Verify with `python3 --version`.

## Installation

```bash
# Core package (HTML/EPUB → Markdown conversion included:
# markdownify + readability-lxml are core dependencies since #146)
pip install -e .

# With office/data formats (XLSX, CSV, JSON, XML)
pip install -e ".[office]"

# With email and OCR (EML, MSG, Tesseract, RapidOCR)
pip install -e ".[email]"

# With PDF extraction (PyMuPDF is AGPL-licensed, hence opt-in)
pip install -e ".[pdf]"
```

### 可选依赖

除 `office`、`email` 外，以下可选依赖组支持特定输入格式：

| 依赖组 | 命令 | 用途 | 体积 |
|--------|------|------|------|
| `[pdf]` | `pip install -e ".[pdf]"` | PDF 提取（PyMuPDF；AGPL 许可，核心安装不含） | ~25MB |
| `[web]` | `pip install -e ".[web]"` | HTML 提取的 docling（AI）质量升级；`markdownify` / `readability-lxml` 已入核心依赖，无需 extra（#146） | ~2GB |
| `[ocr]` | `pip install -e ".[ocr]"` | 图片 OCR（RapidOCR） | ~100MB |
| `[youtube]` | `pip install -e ".[youtube]"` | YouTube `.url` 自动检测 | ~50MB |
| `[audio]` | `pip install -e ".[audio]"` | 音频转录（Whisper） | ~2GB |

- PDF 输入生成 XLIFF 已被正确拦截——此前 `format_type == "PDF"` 因大小写匹配错误从未生效，现已修复为 `"pdf"`。
- `.url` 文件现在被自动检测为 YouTube 源（读取首行 URL 并匹配 YouTube 域名）。

## Quick Start

> **跑测试要先补 extras**：`pip install -e ".[dev,mcp]"`。
> 只装 `.[dev]` 时 MCP 相关用例会在**收集期**报 `ModuleNotFoundError`（`fastmcp` / `anyio`，表现为 6 个 error 而不是用例失败）；
> `.[mcp]` 的定义见本文件后面的「MCP Server」段。裸 `pip install -e .` 只保证产品可用，不保证 `make test` 可跑。

### Python API

```python
from opp import DOCXExtractor, PDFExtractor, PPTXExtractor
from opp.detector import detect_format
from opp.pipeline import OPPPipeline

# Direct extraction
extractor = DOCXExtractor()
result = extractor.extract("document.docx")
print(result.content)

# Auto-detection
fmt, confidence = detect_format("document.docx")
print(f"Format: {fmt.value}, Confidence: {confidence}")

# Full pipeline
pipeline = OPPPipeline(resource_storage_dir="./resources")
result = pipeline.process_file("document.docx")
print(f"Extracted: {len(result.content)} chars, {result.images_stored} images")
```

### CLI

```bash
# Self-check: print supported input/output formats and version
opp --capabilities    # 自证：打印支持的输入/输出格式与版本

# Extract to Markdown
opp --target-format=md document.docx

# Extract to XLIFF for translation
opp --target-format=xlf --source-lang=en --target-lang=zh document.docx

# Generate both MD and XLIFF
opp --target-format=both --source-lang=en --target-lang=zh document.docx

# Custom output directory
opp --target-format=md --output-dir ./output document.docx

# Image OCR
opp --ocr-engine tesseract scan.png

# Batch processing
opp --batch file1.docx file2.pdf file3.pptx
```

> **Note:** Windows `.bat` helper scripts are no longer provided. Use the CLI directly — see examples above.

Supports drag-drop of files **and folders**. Logs saved to `logs/`.

### Output Files

Every extraction produces a `manifest.json` and optionally a `skeleton.zip`:

```
output_dir/
├── document.md              # Extracted Markdown
├── document.xlf             # Extracted XLIFF (translation-ready)
├── document_manifest.json   # Metadata about source and extraction
├── document.skeleton.zip    # Original DOCX/PPTX ZIP (for backfill)
├── document_images/         # Extracted images (when the source has any)
└── logs/                    # Run log (created in the working directory)
```

**Where did my artifacts go?** A successful run stays **silent** on purpose
(stdout is reserved for script-parsed paths, #146). Pass `--print-paths` when
you want the CLI to name them:

```
$ opp spec.docx --target-format md --print-paths
Generated: /abs/path/spec.md
Generated: /abs/path/spec_manifest.json
Generated: /abs/path/spec.skeleton.zip
```

`--json` keeps stdout to a single JSON object (`outputs` carries the same
paths); `-o <path>` names the content file for a single-file run, and
`--output-dir <dir>` moves every artifact into `<dir>`.

#### manifest.json

Records source file info, extraction outputs, and resources:

```json
{
  "manifest_version": "1.0",
  "generated_at": "2026-05-22T14:30:00Z",
  "tool": "OPP",
  "tool_version": "0.2.0",
  "source": {
    "file_path": "/path/to/spec.docx",
    "original_filename": "spec.docx",
    "format": "DOCX",
    "file_size_bytes": 45824,
    "file_hash_md5": "a1b2c3d4e5f6..."
  },
  "extraction": {
    "source_lang": "en",
    "target_lang": "zh",
    "outputs": {
      "markdown": { "path": "spec.md", "paragraph_count": 150, "table_count": 3 },
      "xliff": { "path": "spec.xlf", "trans_unit_count": 42 }
    },
    "images": [
      { "mime_type": "image/png", "width": 800, "height": 600, "data_size_bytes": 24580 }
    ],
    "warnings": []
  },
  "resources": { "storage_dir": "resources", "image_count": 5 },
  "skeleton": {
    "path": "spec.skeleton.zip",
    "format": "ZIP",
    "key_files": ["word/document.xml", "word/styles.xml", "[Content_Types].xml"]
  }
}
```

#### skeleton.zip

Preserves the original OOXML ZIP structure for DOCX/PPTX files. This enables downstream ORF tools to perform XLIFF→DOCX/PPTX backfill by replacing content in the preserved skeleton.

EPUB keeps its original archive too. HTML and XLSX have no archive to keep, so they synthesise the skeleton instead: HTML emits a single `index.html` whose blocks carry `data-trans-unit-id`, and XLSX emits the original workbook bytes plus an `xliff_map.json` sidecar (SpreadsheetML rejects injected attributes). EML/MSG and the data formats emit no skeleton — there is no layout to preserve.

| Format | Key Files Preserved |
|--------|---------------------|
| DOCX | `word/document.xml`, `word/styles.xml`, `word/numbering.xml`, `word/settings.xml`, `[Content_Types].xml` |
| PPTX | All files under `ppt/` prefix (slides, layouts, media)

## Project Structure

```
src/opp/
├── detector.py           # Format auto-detection
├── extractors/           # Document extractors
│   ├── docx.py
│   ├── pptx.py
│   ├── pdf.py
│   ├── xlsx.py
│   ├── csv.py
│   ├── json.py
│   ├── xml.py
│   ├── email.py
│   └── image_ocr.py
├── channels/             # Output formatters
│   ├── table_channel.py   # DataFrame → Markdown table
│   └── keyvalue_channel.py # dict → XLIFF
├── xliff/                # XLIFF 1.2/2.0 generator
├── pipeline.py           # OPPPipeline orchestrator
├── resource_manager.py   # Image deduplication
└── cli.py               # Command-line interface
```

## Architecture

```
                     ┌─────────────────────────────────────────┐
                     │              OPPPipeline                  │
                     │  detect_format() → Extractor → Report   │
                     └─────────────────────────────────────────┘

┌──────────┐    ┌───────────┐    ┌────────────────┐    ┌──────────────┐
│ detector │───▶│ extractors│───▶│resource_manager│───▶│error_handler │
│  magic   │    │  DOCX/...  │    │  MD5 + UUID    │    │ HTML/text    │
└──────────┘    └───────────┘    └────────────────┘    └──────────────┘
```

## Development

uv path (recommended — test deps ride the default `dev` group, so a plain
`uv sync` gives you a runnable pytest):

```bash
uv sync
uv run pytest tests/test_chunker.py tests/test_terms.py -q   # smoke
uv run pytest tests/ -q                                      # full suite
```

pip/extras path (what CI does, see `.github/workflows/ci.yml`):

```bash
pip install -e ".[dev]"
pytest tests/ -v --cov=src/opp --cov-report=term-missing
```

### Test status

[![Test status](https://github.com/1StepMore/Omni_Pre_Processor/actions/workflows/ci.yml/badge.svg)](https://github.com/1StepMore/Omni_Pre_Processor/actions/workflows/ci.yml)

CI runs on the upstream [1StepMore](https://github.com/1StepMore) repo and is
currently green, driven by `.github/workflows/ci.yml` (tests) and
`.github/workflows/publish.yml` (release). The `renanzai40` backup mirrors still
do not run GitHub Actions, so this badge reflects the upstream repo only.

Run the tests locally (from this repo):

```bash
pytest tests/ -q          # full in-repo suite
```

For the suite-level validation entry point (per-repo tier-1 scenario library)
and full per-repo verification guidance, see `AGENTS.md` → "How to validate
this module".

## Test Coverage

| Module | Tests |
|--------|-------|
| detector | 14 |
| resource_manager | 18 |
| error_handler | 18 |
| integration | 25 |
| cli | 18 |
| e2e | 52 |
| xliff | 40+ |
| extractors | 140+ |
| inline formatting | 53 |
| manifest generation | 6 |
| skeleton preservation | 6 |
| **Total** | **544+** |

## Batch Testing

Test files available in `batch_test/` covering all formats.

```bash
opp --target-format=both --source-lang=en --target-lang=zh --output-dir=output batch_test/
```

## Pipeline — Omni Localization Suite

OPP is **Step 1** of the Omni Localization Suite pipeline:

```
┌────────────────────────────────────────────────────────────────────────┐
│                     OMNI LOCALIZATION SUITE                             │
│                                                                        │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐               │
│  │     OPP     │───▶│     OL      │───▶│     ORF      │               │
│  │  (提取)     │    │   (翻译)    │    │   (回写)    │               │
│  └─────────────┘    └─────────────┘    └─────────────┘               │
│                                                                        │
│  Step 1: OPP        Step 2: OL            Step 3: ORF                  │
│  Extract →          Translate →           Backfill →                  │
│  MD + XLIFF +       MD + XLIFF            DOCX/PPTX                   │
│  skeleton.zip                                                    │
└────────────────────────────────────────────────────────────────────────┘
```

### Complete Workflow

```bash
# Step 1: OPP - Extract document to MD/XLIFF + skeleton.zip
opp --target-format=both --source-lang=en --target-lang=zh document.docx
# Output: document.md, document.xlf, document_manifest.json, document.skeleton.zip

# Step 2: OL - Translate to target language
ol translate-md document.md -s en -t zh -o translated/

# Step 3: ORF - Backfill translated content to target format
orf apply-xliff document.docx --xliff translated/document.xlf --output result.docx
```

## Related Projects

- [OL (Omni-Localizer)](https://github.com/1StepMore/Omni_Localizer) - **NEXT STEP** after OPP. Translates MD/XLIFF produced by OPP.
- [ORF (Omni-Re-Formatter)](https://github.com/1StepMore/Omni_Re_Formatter) - Backfills translated content to DOCX/PPTX/EPUB.

## For AI Agents

OPP outputs standardized artifacts for downstream processing:

| Artifact | Description | Used By |
|----------|-------------|---------|
| `{name}.md` | Markdown with YAML frontmatter (`source_lang`, `target_lang`) | OL (translate-md) |
| `{name}.xlf` | XLIFF 1.2/2.0 with `<bx>`/`<ex>` inline tags | OL (translate-xliff) |
| `{name}_manifest.json` | Metadata: source info, output paths, resources | ORF (manifest parser) |
| `{name}.skeleton.zip` | Original DOCX/PPTX ZIP structure | ORF (XLIFF→DOCX backfill) |

**MCP Tools Available:** `extract_document`, `batch_extract`, `detect_format_tool`, `save_skeleton`, `ping`, `validate_xliff`, `get_capabilities`

`generate_markdown` and `generate_xliff` are folded into `extract_document` (`output_path`, `style_mapping`, `embed_images`); their Python functions remain importable for compatibility but are no longer separate MCP tools.

### Floating Image Metadata

For DOCX inputs that contain anchored (floating) images, OPP emits an `is_floating: true` flag alongside `wp_anchor_h` and `wp_anchor_v` fields in `images.json` — both expressed in EMU (English Metric Units, 914400 EMU = 1 inch). The `paragraph_index` for floating drawings is `None` because they are not anchored to a `w:p` element. ORF consumes these fields to reinject `<wp:anchor>` blocks with `<wp:positionH>`/`<wp:positionV>` when backfilling the translated DOCX, preserving the original page layout. Inline images keep the previous JSON shape (no `is_floating` key) so downstream consumers that don't care about floating layout remain unaffected.

## MCP Server (Agent-Facing)

The OPP MCP server provides document extraction capabilities to AI agents via the Model Context Protocol. AI assistants can use these tools to process documents without needing to understand OPP's internal architecture.

### Why Use the MCP Server?

- **Agent integration** - Connect OPP to any MCP-compatible AI assistant
- **stdio transport** - Communication over standard input/output for security
- **7 MCP tools** - Cover all major document formats, plus XLIFF validation and runtime capability discovery
- **Path security** - Directory allowlist prevents unauthorized file access

### Installation

```bash
# Install OPP with MCP server support
pip install -e ".[mcp]"
```

### Quick Start

**Start the server manually:**
```bash
python -m opp.mcp.server
```

**Auto-start with uvx:**
```bash
uvx opp-mcp-server
```

**Auto-start with npx:**
```bash
npx opp-mcp-server
```

### Hermes Configuration

Add OPP to your Hermes agent configuration:

```yaml
agents:
  my-agent:
    tools:
      - name: opp
        type: code
        config:
          server_command: uvx opp-mcp-server
          allowed_directories:
            - /path/to/documents
            - /path/to/output
```

### Available Tools

| Tool | Description |
|------|-------------|
| `extract_document` | Extract content from a single document file. Supports DOCX, PPTX, PDF, XLSX, CSV, JSON, XML, HTML, EPUB, EML, MSG, and images. Returns Markdown and/or XLIFF, optionally writing the generated artifact to `output_path`; Markdown output also takes `style_mapping` and `embed_images`. |
| `batch_extract` | Process multiple files in one request. Takes an array of file paths and processes them sequentially. Returns extraction results for each file. |
| `detect_format_tool` | Identify the file format of a document using magic bytes detection. Works regardless of file extension. Returns format name and confidence score. |
| `save_skeleton` | Save the skeleton ZIP for an extracted document, preserving original OOXML structure (required by ORF `apply-xliff`). |
| `validate_xliff` | Validate an XLIFF 1.2 document against the OASIS XSD schema and trans-unit content rules (inline `xliff_content` or a `file_path`). |
| `get_capabilities` | Return OPP module capabilities: supported input formats, output formats, and the runtime list of MCP tools. |
| `ping` | Health check endpoint. Returns server version and status. |

### Security

The MCP server enforces path validation to prevent unauthorized file access.

**Allowlist configuration:**

```bash
# Via environment variable
export OPP_MCP_ALLOWED_DIRS="/allowed/documents,/allowed/output"

# Via configuration file
# Create opp_mcp_config.yaml with:
# security:
#   allowed_directories:
#     - /path/to/documents
#     - /path/to/output

**Configuration file** (`opp_mcp_config.yaml`):

```yaml
security:
  allowed_directories:
    - <your-documents-dir>
    - <your-output-dir>
    - ./documents

server:
  host: localhost
  port: 8765

extraction:
  default_target_format: md
  ocr_engine: tesseract
```

### Environment Variables

| Variable | Scope | Description | Default |
|----------|-------|-------------|---------|
| `OPP_MCP_ALLOWED_DIRS` | **MCP** | Colon/semicolon-separated allowlist of directories the MCP server can read (e.g. `/docs:/tmp/out`). **Required** for any `opp-mcp-server` tool call to succeed. | (none) |
| `OPP_ALLOWED_DIRECTORIES` | CLI only | Comma-separated allowlist for the CLI's `--resource-dir` guard (`src/opp/cli.py:496`). NOT read by the MCP server. | (none) |
| `OPP_MCP_MAX_FILE_SIZE` | MCP | Max input file size in bytes | `104857600` (100 MB) |
| `OPP_MCP_TIMEOUT` | MCP | Per-tool request timeout in seconds | `300` |
| `OPP_MCP_HOST` | MCP | Bind host | `127.0.0.1` |
| `OPP_MCP_PORT` | MCP | Bind port | `8766` |
| `OMNI_METRICS_DIR` | MCP | Prometheus metrics directory | `/tmp/omni-metrics` |
| `MCP_SHARED_SECRET` | MCP | Shared-secret auth (Phase A4) | (none — auth disabled) |
| `OPP_RESOURCE_STORAGE_DIR` | CLI | Directory for extracted images | `./resources` |
| `OPP_OCR_ENGINE` | CLI | OCR engine | `tesseract` |
| `OPP_OCR_LANG` | CLI | OCR language | `eng` |
| `OPP_LOG_LEVEL` | CLI | Log level | `INFO` |
| `OMNI_LOG_FORMAT` | CLI/MCP | `console` (default) or `json` | `console` |
| `OMNI_TEST_FAKE_LLM=1` | CLI | Mock LLM responses (hermetic testing) | unset |

---

## Validation

The prose OPP master plan was **archived on 2026-08-23** — superseded by the
executable scenario library. It now lives at
`../docs/archive/OPP_VALIDATION_MASTER_PLAN.md` (15 user questions, still
useful as the rationale behind each scenario).

What actually runs is `scenarios/opp/` in the suite repo: 16 scenarios
covering 14 of the input formats (`docx, pptx, pdf, xlsx, csv, json, xml, html,
epub, eml, msg, image/ocr, ipynb, youtube`) plus two DOCX edge cases
(malformed, missing part). **Audio and video have no scenario yet** — they are
advertised by `get_capabilities.py` but not covered here. Fifteen scenarios
are tier 1 (hermetic); the YouTube one is tier 3 because it reaches the
network. Each executes the real OPP CLI and cites its threshold in
`scenarios/STANDARDS.md`.

```bash
# from the suite root, with .venv_ol active
python scripts/validation/run_validation.py --scenario opp-docx-extract --tier 1  # one format
python scripts/validation/run_validation.py --repo opp --tier 1                   # OPP's own 6-scenario library
```

`--scenario` is a case-insensitive substring match on the file stem, so
`--scenario opp --tier 1` selects 24: the 15 hermetic format scenarios plus the
9 `tool-opp-*` agent-surface ones.

For the per-repo entry point and tier semantics, see the suite `AGENTS.md` →
"How to validate".