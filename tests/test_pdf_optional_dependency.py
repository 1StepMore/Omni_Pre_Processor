"""PDF is an optional extra (OPP#218): PyMuPDF is AGPL, not a core dependency.

Two contracts are pinned here:
1. packaging metadata -- ``pymupdf`` lives in the ``pdf`` extra (and ``all``),
   never in the core ``[project].dependencies``;
2. runtime -- importing the PDF extractor without PyMuPDF stays safe, and
   extraction fails with an actionable install hint instead of a bare
   ImportError at import time.
"""
from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pymupdf_is_an_optional_pdf_extra() -> None:
    project = _pyproject()["project"]
    core = project["dependencies"]
    extras = project["optional-dependencies"]

    assert not any(dep.startswith("pymupdf") for dep in core), (
        "pymupdf must not be a core dependency (AGPL, OPP#218)"
    )
    assert any(dep.startswith("pymupdf") for dep in extras["pdf"]), (
        "the pdf extra must carry pymupdf"
    )
    assert any(dep.startswith("pymupdf") for dep in extras["all"]), (
        "the all extra must include PDF support"
    )


def test_pdf_extractor_without_pymupdf_raises_install_hint(monkeypatch, tmp_path) -> None:
    import opp.extractors.pdf as pdf_extractor

    monkeypatch.setattr(pdf_extractor, "fitz", None)

    extractor = pdf_extractor.PDFExtractor()
    with pytest.raises(ImportError) as excinfo:
        extractor.extract(tmp_path / "document.pdf")
    message = str(excinfo.value)
    assert "pymupdf" in message.lower()
    assert 'pip install "omni-pre-processor[pdf]"' in message

    with pytest.raises(ImportError, match=r"\[pdf\]"):
        extractor.extract_toc(tmp_path / "document.pdf")


def test_pdf_module_imports_and_fails_clearly_without_pymupdf() -> None:
    """A real no-PyMuPDF interpreter: import succeeds, extraction hints."""
    code = """
import sys
from pathlib import Path

sys.modules["pymupdf"] = None  # makes `import pymupdf` raise ImportError

from opp.extractors.pdf import PDFExtractor

extractor = PDFExtractor()
assert extractor.supported_extensions() == [".pdf"]
try:
    extractor.extract(Path("missing.pdf"))
except ImportError as exc:
    assert 'omni-pre-processor[pdf]' in str(exc), str(exc)
else:
    raise AssertionError("extraction without pymupdf must fail with a hint")
"""
    subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
