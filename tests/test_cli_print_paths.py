"""Successful runs can name their artifacts — opt-in, so #146 stays intact.

#146 deliberately keeps a healthy run silent: stdout must stay parseable for
output paths, stderr carries only degradation warnings.  Agents still need to
know where the artifacts landed, so ``--print-paths`` prints one
``Generated: <abs path>`` line per artifact and changes nothing by default.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_ENV = {
    **os.environ,
    "OMNI_TEST_FAKE_LLM": "1",
    "PYTHONUNBUFFERED": "1",
    "PYTHONIOENCODING": "utf-8",
    "PYTHONPATH": os.pathsep.join([str(REPO_ROOT / "src"), os.environ.get("PYTHONPATH", "")]).rstrip(
        os.pathsep
    ),
}


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "opp.cli", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=180,
        env=_ENV,
    )


def _html(tmp_path: Path) -> Path:
    src = tmp_path / "in.html"
    src.write_text(
        "<html><body><h1>标题</h1><p>一段正文，足够长以通过最小内容长度检查。</p></body></html>",
        encoding="utf-8",
    )
    return src


def test_default_run_stays_silent(tmp_path: Path) -> None:
    """The #146 contract: no flag ⇒ no output on either stream.

    A plain DOCX is used so no degradation warning is produced either —
    HTML extraction emits one on this machine (markdownify absent).
    """
    from docx import Document

    docx_path = tmp_path / "plain.docx"
    doc = Document()
    doc.add_paragraph("hello world")
    doc.save(str(docx_path))

    proc = _run([str(docx_path), "--target-format", "md"], tmp_path)

    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == ""
    assert proc.stderr == ""


def test_print_paths_names_every_artifact(tmp_path: Path) -> None:
    proc = _run([str(_html(tmp_path)), "--target-format", "md", "--print-paths"], tmp_path)

    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("Generated: ")]
    assert lines, f"no 'Generated:' line: {proc.stdout!r}"
    for line in lines:
        path = Path(line.split("Generated: ", 1)[1])
        assert path.is_absolute() and path.exists(), line
