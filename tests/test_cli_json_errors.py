"""OPP#206: explicit ``--config`` / ``--output-dir`` failures must be loud.

The defect was silent degradation: a missing or unusable ``--config`` fell
back to the default config and still exited 0, and an unwritable
``--output-dir`` escaped as a bare traceback with no ``--json`` envelope.

Contract pinned here (all through the real CLI subprocess):

==========  =============================================  ====
scenario    code                                           rc
==========  =============================================  ====
config      ``OPP_CONFIG_NOT_FOUND``                       2
missing
config      ``OPP_CONFIG_INVALID``                         2
invalid
output dir  ``OPP_OUTPUT_UNWRITABLE``                       1
argparse    ``OPP_USAGE_ERROR``                            2
==========  =============================================  ====

Plus the success control: a normal run still exits 0 with ``success: true``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

_ENV = {
    **os.environ,
    "OMNI_TEST_FAKE_LLM": "1",
    "PYTHONUNBUFFERED": "1",
    "PYTHONIOENCODING": "utf-8",
    "PYTHONPATH": os.pathsep.join(
        [str(REPO_ROOT / "src"), os.environ.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep),
}


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "opp.cli", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=180,
        env=_ENV,
        check=False,
    )


def _payload(proc: subprocess.CompletedProcess) -> dict:
    assert proc.stdout.strip(), f"no JSON envelope; stderr={proc.stderr}"
    return json.loads(proc.stdout.strip())


@pytest.fixture()
def docx(tmp_path: Path) -> Path:
    from docx import Document

    doc = Document()
    doc.add_paragraph("OPP#206 fixture paragraph.")
    path = tmp_path / "in.docx"
    doc.save(str(path))
    return path


def _extract_args(docx: Path, out: Path, *extra: str) -> list[str]:
    return [
        str(docx),
        "--target-format",
        "md",
        "--output-dir",
        str(out),
        *extra,
        "--json",
    ]


def test_success_control_still_reports_success(docx: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"

    proc = _run(_extract_args(docx, out), tmp_path)

    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    payload = _payload(proc)
    assert payload["success"] is True
    assert Path(payload["outputs"]["md"]).exists()


def test_missing_config_is_not_found(docx: Path, tmp_path: Path) -> None:
    missing = tmp_path / "nonexistent" / "x.yaml"

    proc = _run(_extract_args(docx, tmp_path / "out", "--config", str(missing)), tmp_path)

    assert proc.returncode == 2, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    payload = _payload(proc)
    assert payload["success"] is False
    assert payload["error"]["code"] == "OPP_CONFIG_NOT_FOUND"
    assert str(missing) in payload["error"]["message"]
    assert "Traceback (most recent call last)" not in proc.stderr


def test_invalid_config_is_rejected(docx: Path, tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("llm:\n  provider: nowhere\n", encoding="utf-8")

    proc = _run(_extract_args(docx, tmp_path / "out", "--config", str(bad)), tmp_path)

    assert proc.returncode == 2, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    payload = _payload(proc)
    assert payload["success"] is False
    assert payload["error"]["code"] == "OPP_CONFIG_INVALID"
    message = payload["error"]["message"]
    assert str(bad) in message
    # The message names the missing OPP key(s), not just the path.
    assert "html" in message
    assert "Traceback (most recent call last)" not in proc.stderr


def test_unwritable_output_dir_is_reported(docx: Path, tmp_path: Path) -> None:
    # A regular file used as a parent directory makes mkdir fail portably
    # (NotADirectoryError), the same OSError family as /proc/nope.
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    out = blocker / "out"

    proc = _run(_extract_args(docx, out), tmp_path)

    assert proc.returncode == 1, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    payload = _payload(proc)
    assert payload["success"] is False
    assert payload["error"]["code"] == "OPP_OUTPUT_UNWRITABLE"
    assert str(out) in payload["error"]["message"]
    assert "Traceback (most recent call last)" not in proc.stderr


def test_argparse_error_uses_usage_envelope(docx: Path, tmp_path: Path) -> None:
    proc = _run(
        [str(docx), "--target-format", "bogus", "--json"],
        tmp_path,
    )

    assert proc.returncode == 2, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    payload = _payload(proc)
    assert payload["success"] is False
    assert payload["error"]["code"] == "OPP_USAGE_ERROR"
    assert "bogus" in payload["error"]["message"]
