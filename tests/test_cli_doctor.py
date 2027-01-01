"""Tests for ``opp doctor`` and ``opp --version`` (issues #201, #203, #204)."""

from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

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


def _write_config(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_doctor_rejects_sibling_repo_config(monkeypatch, tmp_path) -> None:
    """#203: a config found under a sibling repo is not OPP's."""
    sibling = _write_config(
        tmp_path / "Omni_Re_Formatter" / "config" / "default.yaml",
        "conversion:\n  max_slides: 10\nlogging:\n  level: INFO\n",
    )
    monkeypatch.setenv("OPP_CONFIG_PATH", str(sibling))

    code, out, _ = _run(["doctor"])
    assert code == 1
    assert "[FAIL] config parseable" in out
    assert "not an OPP config" in out
    assert "missing keys:" in out
    assert "export OPP_CONFIG_PATH=" in out


def test_doctor_optional_gaps_warn_and_exit_zero(monkeypatch) -> None:
    """#204: missing optional capabilities degrade, they do not fail the install."""
    real_available = doctor._module_available

    def fake_available(module_name: str) -> bool:
        if module_name in {"weasyprint", "rapidocr_onnxruntime", "PIL"}:
            return False
        return real_available(module_name)

    monkeypatch.setattr(doctor, "_module_available", fake_available)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)

    code, out, _ = _run(["doctor", "--json"])
    assert code == 0
    payload = json.loads(out)
    assert payload["ok"] is True
    assert set(payload["degraded"]) == {"ocr backend", "output rendering engine"}

    human_code, human_out, _ = _run(["doctor"])
    assert human_code == 0
    assert "[WARN] ocr backend" in human_out
    assert "[WARN] output rendering engine" in human_out
    assert "[FAIL]" not in human_out


def test_doctor_config_check_passes_with_valid_opp_config(monkeypatch, tmp_path) -> None:
    """#232: a valid OPP config parses when PyYAML is importable, so rc stays 0."""
    config = _write_config(tmp_path / "opp.yaml", "html:\n  enabled: true\nocr:\n  enabled: false\n")
    monkeypatch.setenv("OPP_CONFIG_PATH", str(config))

    result = doctor._check_config()
    assert result.ok is True
    assert result.name == "config parseable"
    assert "not valid YAML" not in result.detail


def test_doctor_missing_required_check_exits_one(monkeypatch) -> None:
    """A missing required check still drives rc=1."""
    monkeypatch.setattr(
        doctor,
        "_check_config",
        lambda: doctor.CheckResult("config parseable", False, "no config file found"),
    )

    code, out, _ = _run(["doctor"])
    assert code == 1
    assert "[FAIL] config parseable" in out


def test_doctor_json_schema_is_stable() -> None:
    code, out, _ = _run(["doctor", "--json"])
    payload = json.loads(out)

    assert set(payload) == {"schema", "ok", "degraded", "checks"}
    assert payload["schema"] == "opp-doctor/v1"
    assert isinstance(payload["ok"], bool)
    assert isinstance(payload["degraded"], list)
    assert code == (0 if payload["ok"] else 1)

    by_name = {check["name"]: check for check in payload["checks"]}
    assert by_name["config parseable"]["severity"] == "required"
    assert by_name["opp --help"]["severity"] == "required"
    assert by_name["ocr backend"]["severity"] == "optional"
    assert by_name["output rendering engine"]["severity"] == "optional"
    for check in payload["checks"]:
        assert set(check) == {"name", "severity", "status", "detail", "fix"}
        assert check["severity"] in {"required", "optional"}
        assert check["status"] in {"ok", "warn", "fail"}


def test_doctor_summary_line() -> None:
    _, out, _ = _run(["doctor"])
    last = out.strip().splitlines()[-1]
    assert last.startswith("opp doctor: ")
    assert "passed" in last
