"""OPP CLI — Omni Pre-Processor command-line interface.

Entry point: ``opp`` (defined in ``pyproject.toml`` as ``opp.cli:main``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from opp.error_handler import ErrorHandler
from opp import __version__
from opp.logger import setup_logger, get_logger
from opp.pipeline import OPPPipeline

# ── Backward-compatibility re-exports ──────────────────────────────────
# These are imported from the split modules so that existing tests and
# code continue to work when they do ``from opp.cli import <name>`` or
# ``patch("opp.cli.<name>")``.
from opp.cliutils import (  # noqa: F401
    _cache_root,
    _cache_key,
    _relevant_config_for_cache,
    _check_cache,
    _write_cache,
    _clear_opp_cache,
    _load_env_for_opp,
    _load_dotenv_for_opp,
    get_supported_extensions,
    expand_directories,
    _detect_format_from_extension,
    _compute_file_md5,
    _count_xliff_units,
    get_opp_version,
)
from opp.commands.extract import process_single_file  # noqa: F401
from opp.commands.batch import batch_process  # noqa: F401
from opp.commands.mcp import start_mcp  # noqa: F401


# ========== CLI app definition ==========


class _UsageError(Exception):
    """argparse-level usage error captured for the ``--json`` envelope.

    Non-JSON mode keeps argparse's exact behaviour (usage text on stderr and
    ``SystemExit(2)``); under ``--json`` the parser raises this instead so
    ``main()`` can emit ``OPP_USAGE_ERROR`` on stdout (OPP#206).
    """


class _OPPArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that can report usage errors as a JSON envelope."""

    json_mode: bool = False

    def error(self, message: str) -> None:  # type: ignore[override]
        if self.json_mode:
            raise _UsageError(message)
        super().error(message)


def create_parser() -> argparse.ArgumentParser:
    parser = _OPPArgumentParser(
        prog="opp",
        description="OPP - Omni Pre-Processor. Extract content from DOCX, PPTX, PDF, HTML, and EPUB files.",
        epilog="""Examples:
  opp file.docx                          Extract from a single file
  opp folder/                            Process folder (batch mode)
  opp --detect-format file.docx          Auto-detect format and extract
  opp --resource-dir ./output file.docx  Extract and save resources to ./output
  opp --target-format md --output-dir ./out file.html   Generate markdown output
  opp --target-format xlf --source-lang en --target-lang fr file.epub  Generate XLIFF
  opp --ocr-engine tesseract --ocr-lang eng file.png  OCR with Tesseract (English)
  opp --ocr-engine rapidocr file.jpg     OCR with RapidOCR

Action subcommands (sugar for the flags below — the flags still work):
  opp extract <files>                    = opp <files>            (explicit default)
  opp detect <files>                     = opp --detect-format <files>
  opp validate <xliff>                   = opp --validate-xliff <xliff>
  opp capabilities                       = opp --capabilities
  opp clear-cache                        = opp --clear-cache
  opp doctor                             = opp --doctor   (read-only self-check)
  opp --version                          print the OPP version and exit
        """
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"opp {__version__}",
        help="Print the OPP version and exit",
    )

    parser.add_argument(
        "files",
        nargs="*",
        type=Path,
        help="Input files or folders to process (DOCX, PPTX, PDF, HTML, EPUB). Optional when --capabilities is set."
    )

    parser.add_argument(
        "--detect-format",
        action="store_true",
        help="Auto-detect file format before processing"
    )

    parser.add_argument(
        "--resource-dir",
        type=Path,
        default=None,
        help="Directory for storing extracted resources (images, etc.)"
    )

    parser.add_argument(
        "--report",
        choices=["html", "text"],
        default=None,
        help="Generate a report in the specified format (html or text). The report "
             "is written to --report-path, or to "
             "<output-dir>/opp_report_<timestamp>.<ext>; it is never written to "
             "-o/--output, which only names extracted content."
    )

    parser.add_argument(
        "--report-path",
        type=Path,
        default=None,
        help="Destination file for --report. Default: "
             "<output-dir>/opp_report_<timestamp>.<ext>."
    )

    parser.add_argument(
        "--batch",
        action="store_true",
        help="Enable batch processing mode"
    )

    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=None,
        help="Output file for extracted content (must be a file path, "
             "not an existing directory)"
    )

    parser.add_argument(
        "--target-format",
        choices=["md", "xlf", "both", "html"],
        default=None,
        help="Output format for generated files: md (markdown), xlf (XLIFF), both, html (PDF→HTML via pandoc)"
    )

    parser.add_argument(
        "--source-lang",
        type=str,
        default="zh",
        help="Source language code (default: zh — the project's primary translation direction)"
    )

    parser.add_argument(
        "--target-lang",
        type=str,
        default=None,
        help="Target language code (required when --target-format is xlf or both). "
             "Falls back to 'en' for md-only extraction."
    )

    parser.add_argument(
        "--style-map",
        type=str,
        default=None,
        help='JSON mapping of style names to heading levels, e.g. \'{"a5": 1, "a6": 2}\''
    )

    parser.add_argument(
        "--no-embed-images",
        action="store_true",
        default=False,
        help="Embed images as base64 data URIs instead of separate files. "
             "Produces a self-contained markdown file that can be piped through "
             "OL → pandoc without requiring the image directory."
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory for generated files"
    )

    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose output"
    )

    parser.add_argument(
        "--ocr-engine",
        choices=["tesseract", "rapidocr"],
        default=None,
        help="OCR engine to use for image files (default: tesseract if installed)"
    )

    parser.add_argument(
        "--ocr-lang",
        type=str,
        default=None,
        help="Language for Tesseract OCR (e.g., eng, chi_sim) (default: eng)"
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to config file (default: config/default.yaml; opp_config.yaml also accepted with deprecation warning)"
    )

    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Skip the .omni_cache/ cache check (force a fresh extraction)"
    )

    parser.add_argument(
        "--clear-cache",
        action="store_true",
        help="Remove all cached OPP outputs and exit"
    )

    parser.add_argument(
        "--max-file-size", "--max-file-size-mb",
        type=int, default=0,
        help="Reject files larger than this size in MB (default: no limit)"
    )

    parser.add_argument(
        "--log-format",
        choices=["console", "json"],
        default=None,
        help="Log output format (default: console). Also configurable via OMNI_LOG_FORMAT env var.",
    )

    parser.add_argument(
        "--load-dotenv",
        action="store_true",
        help="Load .env file before running (opt-in)"
    )

    parser.add_argument(
        "--capabilities",
        action="store_true",
        help="Print OPP module capabilities (input formats, output formats, available tools) and exit"
    )

    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Run a read-only self-check (python, dependencies, temp dir, config, output engines) and exit"
    )

    parser.add_argument(
        "--validate-xliff",
        action="store_true",
        help="Validate an XLIFF 1.2 file (schema + trans-unit content rules) and exit. "
             "Uses --xliff-content (inline) if provided, otherwise --xliff-file."
    )

    parser.add_argument(
        "--json",
        dest="json",
        action="store_true",
        help="Emit exactly one machine-readable JSON object on stdout "
             "(success, output paths, warnings). Human logs/progress go to stderr."
    )

    parser.add_argument(
        "--print-paths",
        dest="print_paths",
        action="store_true",
        help="Print one 'Generated: <abs path>' line per artifact. Off by default: "
             "a successful run stays silent so scripts can parse stdout (#146)."
    )

    parser.add_argument(
        "--xliff-content",
        type=str,
        default=None,
        help="Inline XLIFF XML string. Used with --validate-xliff (takes precedence over --xliff-file)."
    )

    parser.add_argument(
        "--xliff-file",
        type=str,
        default=None,
        help="Path to .xlf/.xliff file. Used with --validate-xliff (when --xliff-content is not set)."
    )

    return parser


def _build_json_payload(stats: dict) -> dict:
    """Build the single JSON object emitted on stdout under ``--json`` (T-04).

    Single-file runs merge the file's ``outputs`` and (on failure) ``error``
    to the top level; multi-file runs carry a ``files`` list.
    """
    results = stats.get("results", [])
    payload: dict = {
        "success": stats.get("errors", 0) == 0,
        "warnings": [w for r in results for w in r.get("warnings", [])],
    }
    if len(results) == 1:
        r = results[0]
        payload["file"] = r["file"]
        payload["outputs"] = r.get("outputs", {})
        if not r.get("success", True):
            payload["error"] = r.get("error", "processing failed")
    else:
        payload["files"] = results
    return payload


def _error_object(code: str, message: str, hint: str | None = None) -> dict:
    """Build the ``error`` object shared by every CLI error exit.

    ``message`` must be a fixed, caller-safe string: it must never embed
    ``str(exc)``, filesystem paths, or other implementation detail (issue #82).

    §1.6 additive contract fields (existing ``code`` / ``message`` unchanged):

    - ``fix_hint``: actionable, non-empty hint. An explicit ``hint`` argument
      wins; otherwise looks up ``FIX_HINTS`` by ``code``; unknown codes get a
      non-empty fallback.
    - ``retryable``: bool from ``RETRYABLE``; unknown codes default to ``False``.

    The legacy ``hint`` field keeps its exact semantics: present only when an
    explicit ``hint`` is supplied.
    """
    from opp.errors_contract import fix_hint_for, retryable_for

    error: dict = {
        "code": code,
        "message": message,
        "fix_hint": fix_hint_for(code, hint),
        "retryable": retryable_for(code),
    }
    if hint:
        error["hint"] = hint
    return error


def _error_payload(code: str, message: str, hint: str | None = None) -> dict:
    """Build the failure envelope emitted on stdout under ``--json``.

    Single formatting site for every CLI error envelope so the shape
    ``{success, error: {code, message, fix_hint, retryable}, warnings}`` is
    defined exactly once. See :func:`_error_object` for the §1.6 fields.
    """
    return {
        "success": False,
        "error": _error_object(code, message, hint),
        "warnings": [],
    }


def _emit_cli_error(
    args: argparse.Namespace,
    code: str,
    message: str,
    exit_code: int,
    hint: str | None = None,
) -> int:
    """Report a CLI error in the mode the caller asked for (OPP#206).

    ``--json`` gets exactly one envelope on stdout; plain mode gets a short
    line on stderr (never a traceback) and keeps the historical exit codes.
    """
    if getattr(args, "json", False):
        print(json.dumps(_error_payload(code, message, hint=hint), ensure_ascii=False))
    else:
        print(f"opp: error: {message}", file=sys.stderr)
        if hint:
            print(f"opp: hint: {hint}", file=sys.stderr)
    return exit_code


def _validate_explicit_config(args: argparse.Namespace) -> int | None:
    """Validate ``--config`` before any work; never fall back silently.

    Returns an exit code when the explicitly requested config cannot be
    used, ``None`` when it is valid or was not given (OPP#206).
    """
    if args.config is None:
        return None
    from opp.config import OPPConfigError, validate_config_file

    try:
        validate_config_file(args.config)
    except OPPConfigError as exc:
        hint = (
            "check the --config path"
            if exc.code == "OPP_CONFIG_NOT_FOUND"
            else "fix the YAML or remove --config to use the default lookup"
        )
        return _emit_cli_error(args, exc.code, str(exc), 2, hint=hint)
    return None


def _prepare_output_dir(args: argparse.Namespace) -> int | None:
    """Create ``--output-dir`` or fail with OPP_OUTPUT_UNWRITABLE.

    A directory that can be created is created; one that cannot is a loud
    error (exit 1), never a bare traceback (OPP#206).
    """
    if args.output_dir is None:
        return None
    output_dir = Path(args.output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        if not output_dir.is_dir():
            raise NotADirectoryError(f"not a directory: {output_dir}")
        probe = output_dir / f".opp_write_probe_{os.getpid()}"
        try:
            probe.write_bytes(b"")
        finally:
            try:
                probe.unlink()
            except OSError:
                pass
    except OSError as exc:
        return _emit_cli_error(
            args,
            "OPP_OUTPUT_UNWRITABLE",
            f"output directory is not writable: {output_dir}",
            1,
            hint=f"choose a writable --output-dir ({type(exc).__name__}: {exc})",
        )
    return None


def _print_warnings_to_stderr(stats: dict) -> None:
    """Surface per-file extraction warnings on stderr (issue #146).

    Degraded conversions (e.g. a missing optional dependency downgrading
    HTML to raw passthrough) are recorded in ``ExtractionResult.warnings``
    and the manifest JSON, but until now the CLI exited silently, so the
    user only discovered the bad output by opening the file. Warnings must
    never go to stdout (scripts parse stdout for output paths) and they do
    not change the exit code (degradation is not an error). With no
    warnings the CLI stays as quiet as before.
    """
    warnings: list[str] = []
    manifests: list[str] = []
    for r in stats.get("results", []):
        warnings.extend(r.get("warnings", []))
        manifest = (r.get("outputs") or {}).get("manifest")
        if manifest and manifest not in manifests:
            manifests.append(manifest)
    if not warnings:
        return
    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)
    if manifests:
        print(
            "Full degradation record: " + "; ".join(manifests),
            file=sys.stderr,
        )


#: Action subcommands — thin sugar over the existing flags.
#:
#: The flags themselves stay, and stay listed in ``--help``
#: (``tests/test_cli_smoke.py::test_help_mentions_every_doc_flag`` pins that,
#: so an agent reading ``opp --help`` still sees every capability). What the
#: subcommands fix is a different problem: four *different actions* —
#: extract / detect / validate / capabilities — all live behind one command,
#: so choosing the right one means picking the right combination of 28 flags.
#: Naming the action makes that choice unambiguous.
#:
#: ``opp extract`` is the explicit spelling of the default behaviour; it is
#: accepted so callers can be explicit, but changes nothing.
_ACTION_SUBCOMMANDS: dict[str, tuple[str, ...]] = {
    "extract": (),
    "detect": ("--detect-format",),
    "validate": ("--validate-xliff",),
    "capabilities": ("--capabilities",),
    "clear-cache": ("--clear-cache",),
    "doctor": ("--doctor",),
}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in _ACTION_SUBCOMMANDS:
        argv = [*_ACTION_SUBCOMMANDS[argv[0]], *argv[1:]]
    parser = create_parser()
    parser.json_mode = "--json" in argv
    try:
        args = parser.parse_args(argv)
    except _UsageError as exc:
        print(json.dumps(_error_payload("OPP_USAGE_ERROR", str(exc)), ensure_ascii=False))
        return 2
    parser.json_mode = False

    # Issue #208: -o/--output names a file. Passing an existing directory used
    # to surface much later as a bare IsADirectoryError from the write; reject
    # it at argument time with an actionable hint instead (exit 2, like the
    # other argument errors).
    if args.output is not None and os.path.isdir(args.output):
        out = args.output
        return _emit_cli_error(
            args,
            "OPP_INVALID_ARGS",
            f"-o/--output must be a file path, not an existing directory: {out}",
            2,
            hint=f"to write into that directory, pass a file path such as {out / 'report.md'}",
        )

    # Issue #190: `opp` with no input files and no action flag used to run
    # zero files and return 1 with completely empty stdout/stderr. Treat it
    # as a usage error (argparse's rc=2 convention) and say what is missing.
    # ``--json`` already emits a machine-readable OPP_NO_INPUT envelope with
    # exit 1 (pinned by tests/test_issue82_error_codes.py); keep that contract
    # intact - the silent-failure defect only affects the plain, non-JSON call.
    if args.detect_format and not args.files:
        # --detect-format is meaningless without an input and used to exit 1
        # with completely empty stdout/stderr (measured 0.2s, #190 family).
        msg = "--detect-format needs at least one input file"
        if args.json:
            print(json.dumps(_error_payload("OPP_NO_INPUT", msg), ensure_ascii=False))
            return 1
        parser.print_usage(sys.stderr)
        print(f"opp: error: {msg}; see opp --help", file=sys.stderr)
        return 2

    if not args.files and not args.json and not (
        args.capabilities
        or args.validate_xliff
        or args.clear_cache
        or args.doctor
    ):
        parser.print_usage(sys.stderr)
        print(
            "opp: error: no input files and no action flag given; see opp --help",
            file=sys.stderr,
        )
        return 2

    if args.doctor:
        # Read-only self-check (#201): imported lazily so `import opp.cli`
        # stays light, like the other action paths.
        from opp.doctor import run_doctor

        return run_doctor(as_json=args.json)

    # Load .env early so env vars are available for config, LLM auth, etc.
    if args.load_dotenv or os.environ.get("OPP_AUTOLOAD_DOTENV") == "1":
        _load_env_for_opp()

    if args.target_format in ("xlf", "both") and not args.target_lang:
        msg = "--target-lang is required when --target-format is 'xlf' or 'both'"
        if args.json:
            print(json.dumps(
                _error_payload("OPP_INVALID_ARGS", msg),
                ensure_ascii=False,
            ))
            return 2
        parser.error(msg)

    logger = setup_logger(args.verbose)

    if args.clear_cache:
        # A6: short-circuit: clear the cache and exit before any work.
        n = _clear_opp_cache()
        logger.info(f"Cleared {n} cached file(s) from {_cache_root()}")
        return 0

    if args.capabilities:
        # Print module capabilities and exit
        import asyncio as _asyncio
        from opp.mcp.tools.get_capabilities import get_capabilities as _get_caps
        result = _asyncio.run(_get_caps())
        import json as _json
        if result.get("success"):
            content = result["content"]
            print(f"Module: {content.get('module')}")
            print(f"Version: {content.get('version')}")
            print(f"Input formats ({len(content.get('input_formats', []))}): {', '.join(content.get('input_formats', []))}")
            print(f"Output formats: {', '.join(content.get('output_formats', []))}")
            print(f"Tools ({len(content.get('tools', []))}):")
            for tool in content.get("tools", []):
                print(f"  - {tool}")
        else:
            print(_json.dumps(result, indent=2), file=sys.stderr)
        return 0

    if args.validate_xliff:
        # Validate XLIFF and exit
        if not args.xliff_content and not args.xliff_file:
            print("Error: --validate-xliff requires --xliff-content or --xliff-file", file=sys.stderr)
            return 2
        # Call the validator directly (bypass the MCP tool wrapper which
        # requires the validator singleton to be initialized — only the
        # MCP server does that). The CLI uses the validator directly.
        from opp.xliff.validator import XLIFFValidator
        import json as _json
        if args.xliff_content:
            raw_bytes = args.xliff_content.encode("utf-8")
        else:
            raw_bytes = open(args.xliff_file, "rb").read()
        try:
            validator = XLIFFValidator()
            schema_valid, schema_errors = validator.validate_schema(raw_bytes)
            tu_valid, tu_warnings, tu_errors = validator.validate_trans_units(raw_bytes)
        except Exception as e:  # expected: surface validation failure as structured JSON + exit 2
            print(
                _json.dumps(
                    {"success": False, "error": _error_object("OPP_VALIDATE_FAILED", str(e))},
                    indent=2,
                ),
                file=sys.stderr,
            )
            return 2
        result = {
            "success": True,
            "content": {
                "is_valid": bool(schema_valid) and bool(tu_valid),
                "schema_valid": bool(schema_valid),
                "trans_units_valid": bool(tu_valid),
                "schema_errors": list(schema_errors or []),
                "trans_unit_errors": list(tu_errors or []),
                "trans_unit_warnings": list(tu_warnings or []),
                "error_count": len(schema_errors or []) + len(tu_errors or []),
                "warning_count": len(tu_warnings or []),
            },
        }
        print(_json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    # B1: Restrict --resource-dir to prevent path traversal.
    # Allowlist: project root, the platform temp dir, and OPP_ALLOWED_DIRECTORIES.
    #
    # 2026-09-17 (ADR 0007, same defect family as _parse_allowed_dirs): the temp
    # dir used to be the hardcoded literal ``Path("/tmp")``. On Windows ``/tmp``
    # resolves to ``<current drive>:\tmp`` (``D:\tmp`` here), which has nothing to
    # do with ``tempfile.gettempdir()`` (``C:\Users\...\AppData\Local\Temp``) — so
    # the allowlist line above was untrue on Windows and every real temp-dir
    # ``--resource-dir`` was rejected. ``tempfile.gettempdir()`` IS ``/tmp`` on
    # POSIX, so Linux/CI behaviour is unchanged verbatim.
    #
    # NOTE: this file is scanned by tests/test_phase5_opp_hardening.py (P5-T1),
    # which fails on ANY CJK character in cli.py — keep comments here in English.
    if args.resource_dir:
        # 2026-09-17: reuse the MCP-side parser so comma-separated values keep
        # working on Linux/CI while Windows `;` (os.pathsep) also splits correctly.
        from opp.mcp.config import _parse_allowed_dirs

        resolved = args.resource_dir.resolve()
        allowed_dirs = [Path.cwd().resolve(), Path(tempfile.gettempdir()).resolve()]
        allowed_dirs.extend(
            p.resolve()
            for p in _parse_allowed_dirs(os.environ.get("OPP_ALLOWED_DIRECTORIES", ""))
        )
        # 2026-11-06 (ADR 0007 Phase 2B-lite): component-wise containment —
        # the string-prefix test accepted `<allow>-evil` as inside `<allow>`.
        if not any(resolved.is_relative_to(a) for a in allowed_dirs):
            msg = (
                f"--resource-dir '{resolved}' is not within allowed directories. "
                f"Allowed: {', '.join(str(d) for d in allowed_dirs)}"
            )
            if args.json:
                return _emit_cli_error(args, "OPP_USAGE_ERROR", msg, 2)
            parser.error(f"Error: {msg}")

    if args.verbose:
        logger.info(f"OPP CLI v{__version__}")
        logger.info(f"Processing {len(args.files)} input(s)")

    error_handler = ErrorHandler()
    stats = {
        "files_processed": 0,
        "errors": 0,
        "warnings": 0,
        "duration_seconds": 0.0
    }

    all_files = expand_directories(args.files)

    if len(all_files) != len(args.files):
        logger.info(f"Expanded {len(args.files)} input(s) to {len(all_files)} file(s)")

    if not all_files:
        logger.warning("No supported files found")
        if args.json:
            print(json.dumps(
                _error_payload("OPP_NO_INPUT", "No supported files found"),
                ensure_ascii=False,
            ))
            return 1
        # Issue #233: the plain path used to return 1 with zero output because
        # the warning went to an unconfigured logger. Say what was missing on
        # stderr; keep rc=1. The --json contract (OPP_NO_INPUT, rc=1) is pinned
        # by tests/test_issue82_error_codes.py and stays unchanged.
        missing = ", ".join(str(p) for p in args.files)
        print(
            f"opp: error: no supported input files found: {missing}; "
            "check the path exists or run `opp --help`",
            file=sys.stderr,
        )
        return 1

    # Issue #191: a bare extraction with no --target-format used to exit 0
    # with empty stdout/stderr and zero content output (only side artifacts
    # such as the manifest). Fail with an actionable message instead. The
    # detect/batch/resource-dir modes keep their pinned legacy behaviour
    # (they are not plain content extraction).
    #
    # Issue #195: --report used to be in this exemption list, so adding
    # --report silently skipped extraction (and, with -o, wrote the report
    # into the file meant for content). A report is an accompaniment to
    # extraction, not an alternative to it: it no longer changes whether
    # --target-format is required.
    if (
        args.target_format is None
        and not (args.detect_format or args.batch or args.resource_dir)
    ):
        msg = "--target-format is required when extracting content"
        if args.json:
            print(json.dumps(
                _error_payload("OPP_INVALID_ARGS", msg),
                ensure_ascii=False,
            ))
            return 2
        print(f"opp: error: {msg}", file=sys.stderr)
        return 2

    # Issue #191: -o names the extracted content file for a single-file run
    # that produces exactly one content artifact. With multiple files, or
    # with `both` (two artifacts), the meaning is ambiguous, so keep the old
    # naming rules. Caching is keyed on the default <stem>.xlf path, so opt
    # out when -o redirects the output.
    args.content_output = (
        args.output
        if args.output is not None
        and len(all_files) == 1
        and args.target_format in ("md", "xlf", "html")
        else None
    )
    if args.content_output is not None:
        args.no_cache = True

    if len(all_files) > 1 and not args.output_dir:
        args.output_dir = args.files[0].parent / f"{args.files[0].name}_converted"
        try:
            args.output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return _emit_cli_error(
                args,
                "OPP_OUTPUT_UNWRITABLE",
                f"output directory is not writable: {args.output_dir}",
                1,
                hint=f"choose a writable --output-dir ({type(exc).__name__}: {exc})",
            )
        logger.info(f"Batch output directory: {args.output_dir}")

    # OPP#206: an explicit --config / --output-dir must be used or fail
    # loudly. Both checks run before the pipeline does any work.
    config_error = _validate_explicit_config(args)
    if config_error is not None:
        return config_error
    output_error = _prepare_output_dir(args)
    if output_error is not None:
        return output_error

    pipeline = OPPPipeline(
        resource_storage_dir=args.resource_dir or (Path.cwd() / "resources"),
        config_path=args.config,
    )

    stats = batch_process(args, pipeline, stats, error_handler, logger, all_files)

    # Issue #146: degraded extractions previously exited 0 with empty
    # stdout/stderr; the warnings were only buried in the manifest JSON.
    _print_warnings_to_stderr(stats)

    logger.info(f"Completed: {stats['files_processed']} succeeded, {stats['errors']} failed")

    if args.json:
        print(json.dumps(_build_json_payload(stats), ensure_ascii=False))
    elif getattr(args, "print_paths", False):
        # Opt-in (#146 keeps a healthy run silent by default so stdout stays
        # parseable); agents pass --print-paths to learn where artifacts landed.
        _print_generated(stats)

    return 0 if stats["errors"] == 0 else 1


def _print_generated(stats: dict) -> None:
    """Print one ``Generated: <abs path>`` line per artifact (#190, second half).

    A successful run used to be completely silent: ``rc=0`` with empty stdout
    and stderr, so an agent could not tell whether anything was produced or
    where it landed.  Only paths that exist are printed, and each is printed
    once, so the output stays honest when an artifact is legitimately absent.
    """
    for result in stats.get("results", []):
        if not result.get("success", True):
            continue
        outputs = result.get("outputs") or {}
        # An absolute artifact (manifest / skeleton) tells us the output dir,
        # which relative entries ("path" fields) are resolved against.
        base = None
        for value in outputs.values():
            if isinstance(value, str) and value:
                base = Path(value).parent
                break
        printed: list[Path] = []
        for value in outputs.values():
            candidate = None
            if isinstance(value, str) and value:
                candidate = Path(value)
            elif isinstance(value, dict) and value.get("path"):
                candidate = Path(value["path"])
                if not candidate.is_absolute() and base is not None:
                    candidate = base / candidate
            if candidate is None or candidate in printed or not candidate.exists():
                continue
            printed.append(candidate)
            print(f"Generated: {candidate.resolve()}")
    # Reports are not content artifacts, so they are not part of a file's
    # ``outputs`` record; print them after the extraction receipts.
    for report in stats.get("reports", []):
        print(f"Generated: {report}")


def _run_main_with_guard() -> int:
    """Run ``main()`` and convert uncaught exceptions into a safe exit.

    The full traceback is logged server-side via ``get_logger().exception``;
    the ``--json`` envelope carries only a fixed, generic message - raw
    exception text, internal paths, and implementation detail must never
    reach the caller (issue #82, defect 1). The exit code stays 1: the
    deliberate exit-code taxonomy is unchanged.
    """
    try:
        return main()
    except Exception:
        get_logger().exception("Uncaught exception in main")
        if "--json" in sys.argv:
            print(json.dumps(
                _error_payload(
                    "OPP_INTERNAL_ERROR",
                    "Internal error; see server logs for details.",
                ),
                ensure_ascii=False,
            ))
        return 1


if __name__ == "__main__":
    sys.exit(_run_main_with_guard())
