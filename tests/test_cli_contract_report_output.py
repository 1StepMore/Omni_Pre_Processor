"""Contract tests for the ``--report`` / ``-o`` split (#195).

Two defects on the plain (non-JSON) CLI surface:

* ``--report`` wrote the report into the file named by ``-o`` (documented as
  "Output file for extracted content") and skipped extraction entirely;
* ``--report`` silently exempted the run from the ``--target-format``
  requirement, so the same mistake exited 2 without the flag and 0 with it.

A report is an accompaniment to extraction, not an alternative to it: it
gets its own file and never changes whether ``--target-format`` is required.
The #146 silence contract is pinned here too: a healthy default run stays
silent on both streams, and receipts appear only under ``--print-paths``.

These run the CLI as a real subprocess against a synthetic DOCX, like
``tests/test_cli_smoke.py``.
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


@pytest.fixture()
def docx(tmp_path: Path) -> Path:
    from docx import Document

    doc = Document()
    doc.add_heading("标题一", level=1)
    doc.add_paragraph("一段正文，足够长以通过最小内容长度检查。")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "key"
    table.cell(0, 1).text = "value"
    path = tmp_path / "in.docx"
    doc.save(str(path))
    return path


def _generated(proc: subprocess.CompletedProcess) -> list[Path]:
    return [
        Path(line.split("Generated: ", 1)[1])
        for line in proc.stdout.splitlines()
        if line.startswith("Generated: ")
    ]


def test_default_run_stays_silent(docx: Path, tmp_path: Path) -> None:
    proc = _run([str(docx), "--target-format", "md"], tmp_path)

    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == ""


def test_print_paths_names_every_artifact(docx: Path, tmp_path: Path) -> None:
    proc = _run(
        [str(docx), "--target-format", "md", "--print-paths"], tmp_path
    )

    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    paths = _generated(proc)
    names = {p.name for p in paths}
    assert docx.with_suffix(".md").name in names, proc.stdout
    assert any(n.endswith("_manifest.json") for n in names), proc.stdout
    assert any(n.endswith(".skeleton.zip") for n in names), proc.stdout
    for path in paths:
        assert path.exists(), path


def test_output_flag_receipt_matches_disk(docx: Path, tmp_path: Path) -> None:
    target = tmp_path / "custom.md"

    proc = _run(
        [str(docx), "--target-format", "md", "-o", str(target), "--print-paths"],
        tmp_path,
    )

    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert target in _generated(proc), proc.stdout
    assert target.exists()


def test_report_without_target_format_is_usage_error(docx: Path, tmp_path: Path) -> None:
    target = tmp_path / "y.md"

    proc = _run([str(docx), "--report", "text", "-o", str(target)], tmp_path)

    assert proc.returncode == 2, (proc.stdout, proc.stderr)
    assert "--target-format is required when extracting content" in proc.stderr
    assert not target.exists(), "the report must never be written into -o"


def test_report_goes_to_its_own_file_not_into_output(docx: Path, tmp_path: Path) -> None:
    target = tmp_path / "content.md"

    proc = _run(
        [str(docx), "--target-format", "md", "--report", "text", "-o", str(target)],
        tmp_path,
    )

    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert proc.stdout == "", "a healthy default run stays silent (#146)"
    assert proc.stderr == ""
    assert target.exists()
    assert "OPP Error Report" not in target.read_text(encoding="utf-8")
    reports = list(tmp_path.glob("opp_report_*.txt"))
    assert reports, list(tmp_path.iterdir())
    assert "OPP Error Report" in reports[0].read_text(encoding="utf-8")


def test_report_path_flag_controls_destination(docx: Path, tmp_path: Path) -> None:
    target = tmp_path / "content.md"
    report = tmp_path / "nested" / "report.html"

    proc = _run(
        [
            str(docx), "--target-format", "md", "-o", str(target),
            "--report", "html", "--report-path", str(report),
            "--print-paths",
        ],
        tmp_path,
    )

    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert report.exists()
    assert report in _generated(proc), proc.stdout


def test_json_mode_keeps_single_json_object(docx: Path, tmp_path: Path) -> None:
    proc = _run([str(docx), "--target-format", "md", "--json"], tmp_path)

    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    payload = json.loads(proc.stdout)
    assert payload["success"] is True
    assert "outputs" in payload
