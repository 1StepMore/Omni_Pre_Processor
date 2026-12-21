"""``opp doctor`` - read-only self-check for an OPP install (issues #201, #203, #204).

An agent that has just installed OPP needs to know "can I start, and if not,
what is missing". Every probe here is read-only: it inspects the interpreter,
locates modules without importing them, reads the config file, and asks the
OS whether the temp directory is writable. It never writes a file, never
touches the network, and never mutates user state.

Checks are graded:

``required``
    OPP cannot work without it (python, core backends, temp dir, a config
    that actually belongs to OPP, a renderable ``opp --help``). A missing
    required check is a ``[FAIL]`` and makes the exit code 1.
``optional``
    A capability degrades but the install is healthy (OCR backend, a
    PDF-style rendering engine). A missing optional check is a ``[WARN]``
    and never changes the exit code.

Each probe is isolated: a probe that raises is turned into a failure/warning
line instead of a traceback, so ``opp doctor`` always ends with an exit code
and a readable checklist.

JSON contract (``opp doctor --json``)::

    {"schema": "opp-doctor/v1", "ok": bool, "degraded": [str],
     "checks": [{"name", "severity", "status", "detail", "fix"}]}

``severity`` is ``required`` or ``optional``; ``status`` is ``ok`` | ``warn``
| ``fail``. ``ok`` covers required checks only and ``degraded`` lists the
optional checks that are missing.
"""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any

#: Minimum interpreter the CLI itself supports.
MIN_PYTHON = (3, 10)

#: Severity levels (see module docstring).
REQUIRED = "required"
OPTIONAL = "optional"

#: Machine-readable output schema id.
SCHEMA = "opp-doctor/v1"

#: Top-level config keys that identify a file as OPP's config. The shipped
#: ``config/default.yaml`` has both; a sibling repo's config (ORF's
#: ``conversion/pandoc/logging``, OL's LLM pool) has neither (#203).
_OPP_CONFIG_KEYS = frozenset({"html", "ocr"})

#: Directory name of an OPP checkout. A config found inside it is OPP's even
#: when it is a minimal custom file without the marker keys.
_OPP_CHECKOUT_DIR = "Omni_Pre_Processor"

#: Core extraction backends, grouped by the formats they serve.
#: Each entry is ``(import name, pip distribution name)``.
_CORE_BACKENDS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "office backend",
        (
            ("docx", "python-docx"),
            ("pptx", "python-pptx"),
            ("openpyxl", "openpyxl"),
        ),
    ),
    (
        "html/epub backend",
        (
            ("bs4", "beautifulsoup4"),
            ("markdownify", "markdownify"),
            ("readability", "readability-lxml"),
            ("ebooklib", "ebooklib"),
            ("lxml", "lxml"),
        ),
    ),
    ("text/table backend", (("chardet", "chardet"), ("pandas", "pandas"))),
)

#: Optional backends: the base install works without them, but the matching
#: capability degrades, so a missing one is reported as WARN (issue #204).
#: PyMuPDF moved here with the ``pdf`` extra (OPP#218, AGPL licence).
_OPTIONAL_BACKENDS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("pdf backend", (("pymupdf", "pymupdf"),)),
    (
        "ocr backend",
        (
            ("rapidocr_onnxruntime", "rapidocr-onnxruntime"),
            ("PIL", "pillow"),
        ),
    ),
)


@dataclass(frozen=True)
class CheckResult:
    """One checklist row."""

    name: str
    ok: bool
    detail: str = ""
    fix: str = ""
    severity: str = REQUIRED

    @property
    def status(self) -> str:
        """``ok``, ``warn`` (optional missing) or ``fail`` (required missing)."""
        if self.ok:
            return "ok"
        return "warn" if self.severity == OPTIONAL else "fail"

    def as_dict(self) -> dict[str, Any]:
        """JSON shape of this row (stable contract, see module docstring)."""
        return {
            "name": self.name,
            "severity": self.severity,
            "status": self.status,
            "detail": self.detail,
            "fix": self.fix,
        }


def _module_available(module_name: str) -> bool:
    """Return True when *module_name* can be located without importing it."""
    return importlib.util.find_spec(module_name) is not None


def _check_python() -> CheckResult:
    current = platform.python_version()
    ok = sys.version_info >= MIN_PYTHON
    required = ".".join(str(part) for part in MIN_PYTHON)
    return CheckResult(
        "python version",
        ok,
        f"{current} (need >= {required})",
        "" if ok else f"uv python install {required} && uv sync --all-extras",
    )


def _check_modules(name: str, modules: tuple[tuple[str, str], ...]) -> CheckResult:
    missing = [(module, pip_name) for module, pip_name in modules if not _module_available(module)]
    if not missing:
        return CheckResult(name, True)
    missing_names = sorted({pip_name for _, pip_name in missing})
    return CheckResult(
        name,
        False,
        "missing: " + ", ".join(missing_names),
        "pip install " + " ".join(missing_names),
    )


def _check_tempdir() -> CheckResult:
    path = Path(tempfile.gettempdir())
    ok = path.is_dir() and os.access(path, os.W_OK)
    return CheckResult(
        "temp directory writable",
        ok,
        str(path),
        "" if ok else 'mkdir -p "$HOME/tmp" && export TMPDIR="$HOME/tmp"',
    )


def _opp_config_hint() -> str:
    """A copy-pasteable path to this checkout's config, when it exists."""
    candidate = Path(__file__).resolve().parents[2] / "config" / "default.yaml"
    if candidate.is_file():
        return str(candidate)
    return "$PWD/config/default.yaml"


def _missing_opp_identity(path: Path, data: object) -> list[str]:
    """Return the OPP identity markers *path*/*data* lacks; empty means OPP's.

    A config inside an OPP checkout is OPP's by location. Anywhere else it
    must carry at least one OPP-specific top-level key (#203): a config found
    by walking up from a sibling repo would otherwise be reported as PASS.
    """
    if _OPP_CHECKOUT_DIR in path.resolve().parts:
        return []
    keys = set(data) if isinstance(data, dict) else set()
    if keys & _OPP_CONFIG_KEYS:
        return []
    return sorted(_OPP_CONFIG_KEYS)


def _check_config() -> CheckResult:
    """Find the config with the product's own lookup, then check it is OPP's."""
    from opp.config import OPPConfig

    try:
        config_path = OPPConfig().config_path
    except FileNotFoundError:
        return CheckResult(
            "config parseable",
            False,
            "no config file found",
            'export OPP_CONFIG_PATH="$PWD/config/default.yaml"',
        )

    try:
        import yaml
    except ImportError:
        return CheckResult("config parseable", False, "PyYAML is missing", "pip install pyyaml")

    try:
        with open(config_path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except Exception as exc:  # noqa: BLE001 - any bad YAML is a checklist failure, not a crash
        return CheckResult(
            "config parseable",
            False,
            f"{config_path} is not valid YAML ({type(exc).__name__})",
            f"python -c \"import yaml; yaml.safe_load(open('{config_path}'))\""
            "  # then fix the YAML",
        )

    missing = _missing_opp_identity(Path(config_path), data)
    if missing:
        return CheckResult(
            "config parseable",
            False,
            f"found {config_path} but it is not an OPP config (missing keys: {', '.join(missing)})",
            f"export OPP_CONFIG_PATH={_opp_config_hint()}",
        )

    return CheckResult("config parseable", True, str(config_path))


def _check_cli_help() -> CheckResult:
    """Render ``opp --help`` in-process: proves the CLI is wired (#204)."""
    from opp.cli import create_parser

    try:
        help_text = create_parser().format_help()
    except Exception as exc:  # noqa: BLE001 - never traceback from doctor
        return CheckResult(
            "opp --help",
            False,
            f"failed to render ({type(exc).__name__}: {exc})",
            "reinstall OPP: `pip install -e .`",
        )
    if not help_text.strip():
        return CheckResult(
            "opp --help",
            False,
            "rendered no output",
            "reinstall OPP: `pip install -e .`",
        )
    return CheckResult("opp --help", True, "renders")


def _check_output_engines() -> CheckResult:
    """At least one of weasyprint / pdflatex should be able to render output."""
    weasyprint = _module_available("weasyprint")
    pdflatex = shutil.which("pdflatex") is not None
    if weasyprint or pdflatex:
        found = [name for name, ok in (("weasyprint", weasyprint), ("pdflatex", pdflatex)) if ok]
        return CheckResult("output rendering engine", True, "available: " + ", ".join(found))
    return CheckResult(
        "output rendering engine",
        False,
        "neither weasyprint nor pdflatex found; rendered PDF-style output is unavailable",
        'pip install "omni-pre-processor[pdf]"  # or install a TeX engine',
    )


def _safe_run(name: str, severity: str, probe: Callable[[], CheckResult]) -> CheckResult:
    """Run one probe, converting any exception into a row (no traceback)."""
    try:
        result = probe()
    except Exception as exc:  # noqa: BLE001 - doctor must never leak a traceback (#201)
        result = CheckResult(
            name,
            False,
            f"probe raised {type(exc).__name__}",
            "re-run `opp doctor`; if it persists, reinstall with `pip install -e .`",
        )
    if not isinstance(result, CheckResult):
        result = CheckResult(name, False, "probe returned no result", "re-run `opp doctor`")
    return replace(result, severity=severity)


def _probes() -> list[tuple[str, str, Callable[[], CheckResult]]]:
    probes: list[tuple[str, str, Callable[[], CheckResult]]] = [
        ("python version", REQUIRED, _check_python)
    ]
    for name, modules in _CORE_BACKENDS:
        probes.append((name, REQUIRED, partial(_check_modules, name, modules)))
    for name, modules in _OPTIONAL_BACKENDS:
        probes.append((name, OPTIONAL, partial(_check_modules, name, modules)))
    probes.append(("temp directory writable", REQUIRED, _check_tempdir))
    probes.append(("config parseable", REQUIRED, _check_config))
    probes.append(("opp --help", REQUIRED, _check_cli_help))
    probes.append(("output rendering engine", OPTIONAL, _check_output_engines))
    return probes


def collect_checks() -> list[CheckResult]:
    """Run every probe with its severity; a broken probe becomes a row."""
    return [_safe_run(name, severity, probe) for name, severity, probe in _probes()]


def build_report(results: list[CheckResult]) -> dict[str, Any]:
    """Aggregate rows: ``ok`` covers required checks, ``degraded`` optional ones."""
    ok = all(result.ok for result in results if result.severity == REQUIRED)
    degraded = [result.name for result in results if result.severity == OPTIONAL and not result.ok]
    return {
        "schema": SCHEMA,
        "ok": ok,
        "degraded": degraded,
        "checks": [result.as_dict() for result in results],
    }


def run_doctor(as_json: bool = False) -> int:
    """Print the checklist and return 0 when every required probe passed, else 1."""
    results = collect_checks()
    report = build_report(results)

    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    marks = {"ok": "PASS", "warn": "WARN", "fail": "FAIL"}
    for result in results:
        suffix = f": {result.detail}" if result.detail else ""
        print(f"[{marks[result.status]}] {result.name}{suffix}")
        if result.status != "ok" and result.fix:
            print(f"  fix: {result.fix}")

    passed = sum(1 for result in results if result.ok)
    verdict = "ok" if report["ok"] else "blocked"
    summary = f"opp doctor: {verdict} ({passed}/{len(results)} passed"
    if report["degraded"]:
        summary += "; degraded: " + ", ".join(report["degraded"])
    print(summary + ")")

    return 0 if report["ok"] else 1
