"""Tests for ``opp doctor`` and ``opp --version`` (issue #201)."""

from __future__ import annotations

import io
import sys
from contextlib import redirect_stderr, redirect_stdout

import opp
from opp import doctor
from opp.cli import main


def _run(argv: list[str]) -> tuple[int, str, str]:
    """Run ``main(argv)`` and return (exit_code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:  # argparse actions such as --version
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


def test_doctor_passes_on_healthy_machine() -> None:
    code, out, err = _run(["doctor"])
    assert code == 0, out + err
    assert "[PASS]" in out
    assert "[FAIL]" not in out
    assert "Traceback" not in out + err


def test_doctor_reports_missing_backend_with_install_hint(monkeypatch) -> None:
    # A ``None`` entry in sys.modules makes importlib.util.find_spec treat the
    # module as unavailable, exactly like a failed import (no import needed).
    monkeypatch.setitem(sys.modules, "docx", None)

    code, out, _ = _run(["doctor"])
    assert code == 1
    assert "[FAIL] office backend" in out
    assert "pip install python-docx" in out


def test_version_prints_package_version() -> None:
    code, out, _ = _run(["--version"])
    assert code == 0
    assert out.strip() == f"opp {opp.__version__}"


def test_doctor_never_tracebacks_when_probe_raises(monkeypatch) -> None:
    def boom(module_name: str) -> bool:
        raise RuntimeError(f"boom: {module_name}")

    monkeypatch.setattr(doctor, "_module_available", boom)

    code, out, err = _run(["doctor"])
    assert code == 1
    assert "[FAIL]" in out
    assert "Traceback" not in out + err
