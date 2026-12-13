"""``opp doctor`` - read-only self-check for an OPP install (issue #201).

An agent that has just installed OPP needs to know "can I start, and if not,
what is missing". Every probe here is read-only: it inspects the interpreter,
locates modules without importing them, reads the config file, and asks the
OS whether the temp directory is writable. It never writes a file, never
touches the network, and never mutates user state.

Each probe is isolated: a probe that raises is turned into a ``[FAIL]`` line
instead of a traceback, so ``opp doctor`` always ends with an exit code and
a readable checklist.
"""

from __future__ import annotations

import importlib.util
import os
import platform
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

#: Minimum interpreter the CLI itself supports.
MIN_PYTHON = (3, 10)

#: Core extraction backends, grouped by the formats they serve.
#: Each entry is ``(import name, pip distribution name)``.
_CORE_BACKENDS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("pdf backend", (("pymupdf", "pymupdf"),)),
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
#: capability degrades, so a missing one is reported as FAIL with an install
#: command (issue #201).
_OPTIONAL_BACKENDS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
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


def _check_config() -> CheckResult:
    """Find the config with the product's own lookup, then parse it read-only."""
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

        with open(config_path, encoding="utf-8") as handle:
            yaml.safe_load(handle)
    except ImportError:
        return CheckResult("config parseable", False, "PyYAML is missing", "pip install pyyaml")
    except Exception as exc:  # noqa: BLE001 - any bad YAML is a checklist failure, not a crash
        return CheckResult(
            "config parseable",
            False,
            f"{config_path} is not valid YAML ({type(exc).__name__})",
            f"python -c \"import yaml; yaml.safe_load(open('{config_path}'))\"  # then fix the YAML",
        )

    return CheckResult("config parseable", True, str(config_path))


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
        "pip install weasyprint",
    )


def _safe_run(name: str, probe: Callable[[], CheckResult]) -> CheckResult:
    """Run one probe, converting any exception into a FAIL row (no traceback)."""
    try:
        result = probe()
    except Exception as exc:  # noqa: BLE001 - doctor must never leak a traceback (#201)
        return CheckResult(
            name,
            False,
            f"probe raised {type(exc).__name__}",
            "re-run `opp doctor`; if it persists, reinstall with `pip install -e .`",
        )
    if not isinstance(result, CheckResult):
        return CheckResult(name, False, "probe returned no result", "re-run `opp doctor`")
    return result


def _probes() -> list[tuple[str, Callable[[], CheckResult]]]:
    probes: list[tuple[str, Callable[[], CheckResult]]] = [("python version", _check_python)]
    for name, modules in (*_CORE_BACKENDS, *_OPTIONAL_BACKENDS):
        probes.append((name, partial(_check_modules, name, modules)))
    probes.append(("temp directory writable", _check_tempdir))
    probes.append(("config parseable", _check_config))
    probes.append(("output rendering engine", _check_output_engines))
    return probes


def run_doctor() -> int:
    """Print the checklist and return 0 when every probe passed, else 1."""
    results = [_safe_run(name, probe) for name, probe in _probes()]

    all_ok = True
    for result in results:
        if result.ok:
            suffix = f" ({result.detail})" if result.detail else ""
            print(f"[PASS] {result.name}{suffix}")
            continue
        all_ok = False
        suffix = f" ({result.detail})" if result.detail else ""
        print(f"[FAIL] {result.name}{suffix}")
        if result.fix:
            print(f"  fix: {result.fix}")

    return 0 if all_ok else 1
