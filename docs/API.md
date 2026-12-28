# OPP API Reference

Complete reference for every command-line flag, every MCP tool, every error code, and every exit code exposed by the Omni Pre-Processor (OPP) package.

Package: `omni-pre-processor` (PyPI distribution) / `opp` (Python import)
Version: 0.9.1
Source: `Omni_Pre_Processor/src/opp/`
Console scripts: `opp`, `opp-mcp-server`

---

## Table of Contents

1. [CLI reference](#cli-reference)
2. [MCP tools reference](#mcp-tools-reference)
3. [Environment variables](#environment-variables)
4. [Output artifacts](#output-artifacts)
5. [Error codes](#error-codes)
6. [Exit codes](#exit-codes)
7. [Python API (selected)](#python-api-selected)

---

## CLI reference

The CLI is implemented in `src/opp/cli.py` using `argparse`. Run `opp --help` for inline docs.

### Synopsis

```bash
opp [OPTIONS] FILE [FILE ...]
```

`FILE` can be a single document, a list of documents, or a folder (auto-expanded recursively). Supported extensions: `.docx`, `.pptx`, `.pdf`, `.html`, `.epub`, `.eml`, `.msg`, `.png`, `.jpg`, `.jpeg`, `.tiff`, `.bmp`.

### All flags

| Flag | Type | Default | Description |
|------|------|---------|-------------|
| `files` | positional | (required) | One or more input files or folders. |
| `--detect-format` | bool | `False` | Auto-detect file format by magic bytes before processing. |
| `--resource-dir PATH` | path | (CWD/resources) | Directory for extracted images and resources. |
| `--report {html,text}` | choice | (none) | Generate error/processing report after run. |
| `--batch` | bool | `False` | Enable explicit batch processing mode. |
| `-o, --output PATH` | path | (none) | Output file for the report (used with `--report`). |
| `--target-format {md,xlf,both}` | choice | (none) | Output format(s) to generate. |
| `--source-lang CODE` | string | `zh` | Source language code (XLIFF: identifies source). |
| `--target-lang CODE` | string | (required for xlf/both) | Target language code. Falls back to `en` for `md`-only. |
| `--style-map JSON` | string | (none) | `'{"a5":1,"a6":2}'` — map DOCX/PPTX style names to heading levels. |
| `--no-embed-images` | bool | `False` | Write images as separate files (default: base64 inline). |
| `--output-dir PATH` | path | (input parent) | Output directory for generated files. |
| `-v, --verbose` | bool | `False` | Enable verbose logging. |
| `--ocr-engine {tesseract,rapidocr}` | choice | (none) | OCR engine for image files. |
| `--ocr-lang CODE` | string | (none) | Tesseract language code (`eng`, `chi_sim`, ...). |
| `--config PATH` | path | (none) | Path to config file (`config/default.yaml` by default; `opp_config.yaml` also accepted with deprecation warning). |
| `--no-cache` | bool | `False` | Skip the `~/.omni_cache/opp/` cache check. |
| `--clear-cache` | bool | `False` | Remove all cached OPP outputs and exit immediately. |
| `--max-file-size MB` | int | `0` (unlimited) | Reject files larger than this size in MB. |

### Examples

```bash
# Markdown extraction (default: source-lang=zh, target-lang=en)
opp --target-format=md document.docx

# XLIFF for translation pipeline
opp --target-format=xlf --source-lang=en --target-lang=zh document.docx

# Both MD + XLIFF in one run
opp --target-format=both --source-lang=en --target-lang=zh document.docx

# Auto-detect format and report
opp --detect-format --report=html -o report.html document.docx

# OCR a scanned image
opp --ocr-engine=tesseract --ocr-lang=eng scan.png

# Batch process a folder
opp --target-format=both --output-dir=./out ./batch_test/

# Force re-extraction (bypass cache)
opp --no-cache --target-format=xlf --target-lang=fr file.epub

# Clear the global OPP cache
opp --clear-cache
```

---

## MCP tools reference

The MCP server is `opp.mcp.server` (entry point: `opp-mcp-server`). It uses `mcp.server.Server` + `mcp.server.stdio.stdio_server` (stdin/stdout transport). All tool functions are also importable as module-level async functions for direct in-process tests. The source-of-truth registry is `_TOOL_SCHEMAS` / `_TOOL_DISPATCH` in `src/opp/mcp/server.py`; the same seven tools are enumerated in `AGENTS.md` ("MCP tools (7 total)") and readable at runtime via the `get_capabilities` tool. Every one of the seven is documented below.

The former `generate_markdown` / `generate_xliff` tools are merged into `extract_document` (`output_path`, `style_mapping`, `embed_images`). Their Python functions remain importable from `opp.mcp.tools.generate` for compatibility, but they are not separately exposed or dispatched.

Security layers (applied per tool): token-bucket rate limiter, optional `MCP_SHARED_SECRET` auth, `PathValidator` (allowlist + extension whitelist + size + symlink checks).

All tool responses are JSON-encoded `dict`s returned as a single `TextContent` block. Every tool — including `ping` — returns the uniform envelope below.

**Success envelope**

```json
{ "success": true, "content": { ... } }
```

**Error envelope** (from `@mcp_error_boundary`; the flat `error_code`/`message` and `error` aliases are kept for backward compatibility)

```json
{
  "success": false,
  "error": {
    "code": "OPP_PATH_DENIED",
    "message": "Access to the requested path was denied.",
    "fix_hint": "Use a path inside OPP_MCP_ALLOWED_DIRS (no '..', no escaping symlinks) and re-issue.",
    "retryable": false
  },
  "error_code": "OPP_PATH_DENIED",
  "message": "Access to the requested path was denied.",
  "fix_hint": "Use a path inside OPP_MCP_ALLOWED_DIRS (no '..', no escaping symlinks) and re-issue.",
  "retryable": false,
  "recovery": { "strategy": "use_allowed_path", "hint": "Use a path inside OPP_MCP_ALLOWED_DIRS ..." }
}
```

The `error` object also carries two additive §1.6 contract fields (OPP#230): `fix_hint` is a fixed, actionable, non-empty string (an explicit caller hint wins; unknown codes get a generic fallback), and `retryable` is a bool saying whether re-issuing can help (unknown codes default to `false`). The legacy `code` / `message` pair is unchanged; the CLI `--json` envelope carries the same two fields under `error`.

`content` is present only on success. The per-tool payload keys below all live under `content`.

The `traceparent` request parameter is currently advertised only on `extract_document`; the dispatcher consumes it to parent the call's span and, when tracing is active, echoes the propagated value back under `content.traceparent`.

### 1. `extract_document`

Extract content from a single document. Returns Markdown and/or XLIFF as text in the response; when `output_path` is given the generated artifact is also written to disk. This tool also carries the merged `generate_markdown` / `generate_xliff` capabilities.

**Input schema**

| Param | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `file_path` | string | yes | — | Absolute path to the source document. |
| `output_formats` | string \| string[] | no | `["md"]` | One or more of `md`, `xlf`, `both`. |
| `source_lang` | string | no | `zh` | Source language code. |
| `target_lang` | string | no | `en` | Target language code. |
| `resource_dir` | string | no | (none) | Directory for extracted resources. Must be inside an allowed directory. |
| `output_path` | string | no | (none) | Write the generated artifact here. With one requested format (`md` or `xlf`) it is used verbatim; with `both` it is a stem and the `.md` / `.xlf` siblings are written (e.g. `out.md` → `out.md` + `out.xlf`). Must be inside an allowed directory. |
| `style_mapping` | object<string,int> | no | (none) | Style name → heading level overrides for Markdown output. |
| `embed_images` | bool | no | `true` | Markdown only. `true` writes images to a sibling `<output_stem>_images` directory and references them by relative path; `false` embeds base64 data URIs. |
| `verbose` | bool | no | `false` | Include extra metadata (`detected_format`, `confidence`, `processing_steps`) under `content`. |
| `ocr_lang` | string | no | `"eng"` | OCR language code (e.g. `chi_sim`, `jpn`, `fra`). |
| `traceparent` | string | no | (none) | Optional W3C Trace Context header. The dispatcher makes this call's span a child of the upstream trace and echoes the propagated value under `content.traceparent`. |
| `auth_token` | string | no | (none) | Shared secret (only required if `MCP_SHARED_SECRET` is set). |

**Output schema (success)** — payload under `content`:

```json
{
  "success": true,
  "content": {
    "content": "# Raw extracted text ...",
    "format_type": "docx",
    "images_stored": 5,
    "duration_ms": 412.7,
    "errors": [],
    "warnings": [],
    "extraction_result": {
      "paragraphs": [{ "text": "...", "style": "Normal", "level": 0, "chapter": null, "page": null }],
      "tables": [{ "headers": ["A", "B"], "rows": [["1", "2"]] }],
      "images": [{ "mime_type": "image/png", "width": 800, "height": 600, "data_base64": "..." }],
      "attachments": [],
      "metadata": { "page_count": 3, "file_size": 45824, "format_type": "docx" },
      "warnings": [],
      "is_transcription": false
    },
    "suggested_pipeline": "md",
    "md_content": "---\nsource_lang: zh\ntarget_lang: en\n---\n\n# Title\n...",
    "md_output_path": "/path/to/document.md",
    "images_dir": "/path/to/document_images",
    "images_json_path": "/path/to/document.images.json",
    "xliff_content": "<?xml version=\"1.0\"?>\n<xliff ...>...</xliff>",
    "xliff_units_count": 42,
    "xliff_output_path": "/path/to/document.xlf",
    "skeleton_path": "/path/to/document.skeleton.zip",
    "traceparent": "00-4bf92f...-00f067...-01"
  }
}
```

Only the keys relevant to the request are present: `md_content`/`images_dir` for `md`/`both`; `xliff_content`/`xliff_units_count` for `xlf`/`both`; `images_json_path` when images exist; `skeleton_path` for DOCX/PPTX/EPUB inputs; `detected_format`/`confidence`/`processing_steps` only when `verbose=true`; `traceparent` only when tracing is active. With an explicit `output_path`, `md_output_path` / `xliff_output_path` report the written files; for a single requested format the same path is also returned as `output_path`, while `both` returns `output_paths: {"md": ..., "xlf": ...}`. A rejected XLIFF generation surfaces `error_code: OPP_XLIFF_UNSUPPORTED` (e.g. PDF input).

**Example call**

```json
{
  "tool": "extract_document",
  "params": {
    "file_path": "/data/contracts/lease.docx",
    "output_formats": "both",
    "source_lang": "en",
    "target_lang": "zh"
  }
}
```

**Persisting output** — pass `output_path` to have the generated Markdown/XLIFF written to disk; without it the response carries only text and the caller (agent or test) must write it if persistence is required.

---

### 2. `batch_extract`

Process multiple files in one request. Each file is validated and processed sequentially.

**Input schema**

| Param | Type | Required | Default |
|-------|------|----------|---------|
| `file_paths` | string[] | yes | — |
| `output_formats` | string \| string[] | no | `["md"]` |
| `source_lang` | string | no | `zh` |
| `target_lang` | string | no | `en` |
| `auth_token` | string | no | (none) |

**Output schema**

```json
{
  "success": true,
  "content": {
    "results": [
      {
        "file_path": "/data/a.docx",
        "success": true,
        "content": "# Raw extracted text ...",
        "format_type": "docx",
        "images_stored": 0,
        "duration_ms": 210.4,
        "errors": [],
        "warnings": [],
        "extraction_result": { "...": "..." },
        "md_content": "...",
        "xliff_content": "...",
        "xliff_units_count": 23
      }
    ],
    "successful": 1,
    "failed": 0,
    "total_duration_ms": 1234.5
  }
}
```

If any file fails path validation up-front, the whole call returns an error envelope (`success: false`, `error_code: OPP_PATH_DENIED`) with a top-level `validation_errors` array and no `content` key. Per-file failures during processing populate an individual `{success: false, error_code: OPP_EXTRACTION_FAILED}` entry but the call still returns `success: true` overall.

---

### 3. `detect_format_tool`

Magic-bytes file format detection (extension-agnostic).

**Input schema**

| Param | Type | Required |
|-------|------|----------|
| `file_path` | string | yes |
| `auth_token` | string | no |

**Output**

```json
{ "success": true, "content": { "format": "docx", "confidence": 1.0 } }
```

`format` is one of: `docx`, `pptx`, `pdf`, `xlsx`, `csv`, `json`, `xml`, `html`, `epub`, `email`, `image`, `ipynb`, `youtube`, `unknown`.

---

### 4. `save_skeleton`

Save the original DOCX/PPTX ZIP skeleton (required by ORF `apply_xliff` for XLIFF→DOCX/PPTX backfill).

**Input schema**

| Param | Type | Required | Default |
|-------|------|----------|---------|
| `file_path` | string | yes | — |
| `base_name` | string | no | `document` |
| `output_dir` | string | no | (input's parent) |
| `auth_token` | string | no | (none) |

**Output**

```json
{
  "success": true,
  "content": {
    "skeleton_path": "/data/document.skeleton.zip"
  }
}
```

Key files preserved in the skeleton:
- DOCX: `word/document.xml`, `word/styles.xml`, `word/numbering.xml`, `word/settings.xml`, `[Content_Types].xml`
- PPTX: everything under `ppt/` (slides, layouts, media)

---

### 5. `ping`

Health check. Like every tool it passes through `@mcp_error_boundary` and is subject to the rate limiter and shared-secret check.

**Input schema**

| Param | Type | Required |
|-------|------|----------|
| `auth_token` | string | no |

**Output**

```json
{ "success": true, "content": { "version": "0.9.1", "status": "ok" } }
```

`content.version` is `opp.__version__` (best-effort; falls back to the installed distribution version).

---

### 6. `validate_xliff`

Validate an XLIFF 1.2 document against the OASIS XSD schema and the trans-unit content rules (non-empty source, unique IDs, valid language codes). Pass either inline `xliff_content` (preferred for agent workflows), `file_path`, or its pipeline alias `xliff_path`; if `xliff_content` is supplied it wins. Providing both `file_path` and `xliff_path` is rejected as ambiguous. The result is a successful call even when the XLIFF is invalid — inspect `content.is_valid`.

**Input schema**

| Param | Type | Required | Description |
|-------|------|----------|-------------|
| `xliff_content` | string | no | Inline XLIFF XML. Takes precedence over the path parameters if provided. |
| `file_path` | string | no | Path to a `.xlf`/`.xliff` file, used only when `xliff_content` is absent. Must pass `PathValidator`. |
| `xliff_path` | string | no | Accepted alias for `file_path` (the name ORF/`apply_xliff` and the PEMT runbook use). Same validation as `file_path`; provide only one of `file_path` / `xliff_path`. |
| `auth_token` | string | no | Shared secret (only required if `MCP_SHARED_SECRET` is set). |

At least one of `xliff_content` / `file_path` / `xliff_path` is required; otherwise the call returns `error_code: OPP_INVALID_INPUT`. Supplying both `file_path` and `xliff_path` also returns `error_code: OPP_INVALID_INPUT` with the message `Provide only one of file_path / xliff_path.`

**Output schema (success)**

```json
{
  "success": true,
  "content": {
    "is_valid": false,
    "schema_valid": true,
    "trans_units_valid": false,
    "schema_errors": [],
    "trans_unit_errors": ["trans-unit id='2': source is empty"],
    "trans_unit_warnings": [],
    "errors": [
      {"code": "EMPTY_SOURCE", "message": "trans-unit id='2': <source> element is empty", "line": 5, "column": null}
    ],
    "error_count": 1,
    "warning_count": 0
  }
}
```

`content.errors` is the structured form of the same failures, each entry carrying a stable `code` (`MALFORMED_XML`, `SCHEMA_ERROR`, `EMPTY_ID`, `DUPLICATE_ID`, `MISSING_SOURCE`, `EMPTY_SOURCE`) plus best-effort `line`/`column`. The `schema_errors` / `trans_unit_errors` string lists are kept unchanged for back-compat.

---

### 7. `get_capabilities`

Self-description tool. Returns the module's static capabilities, including the runtime tool list, so an agent can discover what the server exposes without hardcoding it.

**Input schema**

| Param | Type | Required |
|-------|------|----------|
| `auth_token` | string | no |

**Output schema (success)** — `content.input_formats` currently lists 14 values (`docx`, `pptx`, `pdf`, `xlsx`, `csv`, `json`, `xml`, `html`, `epub`, `eml`, `msg`, `image`, `youtube`, `ipynb`); `content.tools` lists all seven MCP tools.

```json
{
  "success": true,
  "content": {
    "module": "opp",
    "version": "0.9.1",
    "input_formats": ["docx", "pptx", "pdf", "xlsx", "csv", "json", "xml", "html", "epub", "eml", "msg", "image", "youtube", "ipynb"],
    "output_formats": ["md", "xliff"],
    "tools": ["extract_document", "batch_extract", "detect_format_tool", "save_skeleton", "ping", "validate_xliff", "get_capabilities"]
  }
}
```

---

## Environment variables

| Variable | Applies to | Purpose | Default |
|----------|-----------|---------|---------|
| `OPP_MCP_ALLOWED_DIRS` | MCP | Colon/semicolon-separated allowlist of directories the MCP can read. Fallback when the unified `MCP_ALLOWED_DIRECTORIES` is unset. | (none — no dirs allowed) |
| `MCP_ALLOWED_DIRECTORIES` | MCP | Unified cross-module allowlist; takes precedence over `OPP_MCP_ALLOWED_DIRS` when set. | (none) |
| `OPP_MCP_MAX_FILE_SIZE` | MCP | Max input file size in bytes. | `100_000_000` (100MB) |
| `OPP_MCP_TIMEOUT` | MCP | Per-tool request timeout in seconds (`MCP_TOOL_TIMEOUT` takes precedence). | `120` |
| `OPP_MCP_HOST` | MCP | Bind host (informational, stdio transport). | `127.0.0.1` |
| `OPP_MCP_PORT` | MCP | Bind port (informational, stdio transport). | `8766` |
| `OPP_ALLOWED_DIRECTORIES` | CLI | Comma-separated allowlist for `--resource-dir`. | (CWD + /tmp) |
| `OMNI_CACHE_DIR` | CLI | Override the OPP cache root. | `~/.omni_cache/` |
| `OPP_OCR_ENGINE` | CLI | `tesseract` or `rapidocr` (set by `--ocr-engine`). | (auto) |
| `OPP_OCR_LANG` | CLI | Tesseract language. | `eng` |
| `MCP_SHARED_SECRET` | MCP | If set, every tool call must pass `auth_token=<secret>`. | (disabled) |
| `OMNI_TEST_FAKE_LLM` | All | Set by the Omni test suite to bypass LLM seams. | (off) |

> **MCP critical note** — the env var is `OPP_MCP_ALLOWED_DIRS`, NOT `OPP_ALLOWED_DIRECTORIES`. Setting the wrong name silently results in an empty allowlist and every tool call returns `OPP_PATH_DENIED`.

---

## Output artifacts

A successful CLI run with `--target-format=both` writes:

```
<output_dir>/
├── <stem>.md                  # Markdown with YAML frontmatter
├── <stem>.xlf                 # XLIFF 1.2 with <bx>/<ex> inline tags
├── <stem>_manifest.json       # Source + extraction metadata
├── <stem>_images.json         # (if images) Image positions and floating metadata
├── <stem>_images/             # (if images, only when --no-embed-images)
└── <stem>.skeleton.zip        # (DOCX/PPTX only) Original ZIP for ORF backfill
```

`manifest.json` top-level keys: `manifest_version`, `request_id`, `generated_at`, `tool`, `tool_version`, `source`, `extraction`, `resources`, `skeleton` (if any).

---

## Error codes

Returned in tool responses as `error_code` (and sometimes mirrored in `message`/`error` for back-compat). Every code maps to a static `fix_hint` / `retryable` pair in `src/opp/errors_contract.py`, surfaced as the additive §1.6 fields on each error envelope.

| Code | Source | Meaning |
|------|--------|---------|
| `OPP_UNKNOWN_TOOL` | dispatcher | The tool name is not registered. |
| `OPP_INTERNAL_ERROR` | error boundary | Uncaught exception; check server logs. |
| `OPP_FILE_NOT_FOUND` | error boundary | A required file does not exist. |
| `OPP_PERMISSION_DENIED` | error boundary | Filesystem permission error. |
| `OPP_INVALID_INPUT` | error boundary | ValueError — bad parameter or unsupported format. |
| `OPP_MISSING_KEY` | error boundary | A required dict key was missing. |
| `OPP_TIMEOUT` | error boundary | Operation exceeded time limit. |
| `OPP_NOT_IMPLEMENTED` | error boundary | Feature is not yet implemented. |
| `OPP_PATH_DENIED` | error boundary | Path failed allowlist/extension/symlink check. |
| `OPP_RESOURCE_EXHAUSTED` | error boundary | Memory or image-count limit hit. |
| `AUTH_FAILED` | auth | `MCP_SHARED_SECRET` mismatch. |
| `RATE_LIMITED` | rate limiter | Token bucket exhausted. |

CLI exit messages use human strings; the above codes only appear in MCP responses.

---

## Exit codes

| Code | Meaning | Trigger |
|------|---------|---------|
| `0` | Success | All files processed, `stats["errors"] == 0`. |
| `1` | Partial or total failure | `stats["errors"] > 0`, unknown format, or no supported files found. |
| `1` | Uncaught exception | Any exception escaping `main()` triggers `sys.exit(1)` in the `__main__` block. |

`--clear-cache` is the only CLI flag that exits 0 without doing extraction work (cache count is reported in the log).

---

## Python API (selected)

The full surface lives in `src/opp/__init__.py` and the `extractors/` package. Selected high-value entry points:

```python
from opp import DOCXExtractor, PDFExtractor, PPTXExtractor, MarkdownGenerator
from opp.detector import detect_format, FormatType
from opp.pipeline import OPPPipeline

# Direct extractor
ext = DOCXExtractor()
result = ext.extract("contract.docx")
print(result.content)

# Auto-detect
fmt, confidence = detect_format("mystery_file")
print(fmt.value, confidence)

# Full pipeline (detect → extract → manage resources → report)
pipeline = OPPPipeline(resource_storage_dir="./resources")
result = pipeline.process_file("contract.docx")
print(result.content, result.images_stored)
```

Dataclasses: `ExtractionResult`, `DocumentMetadata`, `ImageData`, `ParagraphData`, `SlideData`, `TableData` — all in `opp.utils.dataclasses`.

XLIFF: `XLIFFFileGenerator`, `XLIFFValidator`, `XLIFFTransUnit`, `XLIFFFileAttributes`, `XLIFFUnitState` — in `opp.xliff`.
