"""The CLI must speak: no silent rc=1, and a successful run names its artifacts.

Two defects from the same family (#190):

* ``opp --detect-format`` with no input exited 1 with empty stdout *and*
  stderr — indistinguishable from a crash.
* A successful extraction exited 0 with empty stdout *and* stderr — the agent
  could not tell whether anything was produced or where it landed.

These run the CLI as a real subprocess, like ``tests/test_cli_smoke.py``.
"""

from __future__ import annotations

import json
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


def test_detect_format_without_input_speaks(tmp_path: Path) -> None:
    proc = _run(["--detect-format"], tmp_path)

    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "--detect-format needs at least one input file" in proc.stderr
    assert proc.stdout.strip() == ""


def test_successful_run_names_every_artifact(tmp_path: Path) -> None:
    src = _html(tmp_path)
    proc = _run([str(src), "--target-format", "md"], tmp_path)

    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("Generated: ")]
    assert lines, f"no 'Generated:' line in stdout: {proc.stdout!r}"

    for line in lines:
        path = Path(line.split("Generated: ", 1)[1])
        assert path.is_absolute(), line
        assert path.exists(), line

    # The content artifact itself must be among them.
    assert any(line.endswith(".md") for line in lines), lines


def test_json_mode_stays_single_object(tmp_path: Path) -> None:
    src = _html(tmp_path)
    proc = _run([str(src), "--target-format", "md", "--json"], tmp_path)

    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    payload = json.loads(proc.stdout)
    assert payload["success"] is True
    assert payload["outputs"]["md"].endswith(".md")
