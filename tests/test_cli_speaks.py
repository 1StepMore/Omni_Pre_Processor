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


def test_output_directory_fails_fast_208(tmp_path: Path) -> None:
    """#208: -o <existing dir> is a usage error with an actionable hint."""
    src = _html(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    proc = _run([str(src), "--target-format", "md", "-o", str(out_dir)], tmp_path)

    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "must be a file path, not an existing directory" in proc.stderr
    assert str(out_dir / "report.md") in proc.stderr
    assert "Is a directory" not in proc.stderr


def test_output_directory_json_envelope_208(tmp_path: Path) -> None:
    """#208: --json reports the directory mistake as a structured error."""
    src = _html(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    proc = _run(
        [str(src), "--target-format", "md", "-o", str(out_dir), "--json"],
        tmp_path,
    )

    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    payload = json.loads(proc.stdout)
    assert payload["success"] is False
    assert payload["error"]["code"] == "OPP_INVALID_ARGS"
    assert str(out_dir) in payload["error"]["message"]
    assert str(out_dir / "report.md") in payload["error"]["hint"]


def test_output_file_path_still_works_208(tmp_path: Path) -> None:
    """#208 must not change the normal -o <file> behaviour."""
    src = _html(tmp_path)
    target = tmp_path / "out.md"

    proc = _run([str(src), "--target-format", "md", "-o", str(target)], tmp_path)

    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert target.exists()
