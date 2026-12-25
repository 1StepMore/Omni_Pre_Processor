"""Tests for scripts/quality_gate.py (deterministic L2 quality gate)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "quality_gate.py"
FIXTURE_HAIER = REPO_ROOT / "tests" / "fixtures" / "opp__haier.txt"


def run_gate(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )


def _write(tmp_path: Path, name: str, content: str) -> Path:
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return p


# --- good sample ---

def test_haier_fixture_is_clean():
    assert FIXTURE_HAIER.exists(), f"fixture missing: {FIXTURE_HAIER}"
    result = run_gate(str(FIXTURE_HAIER), "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["files"] == 1
    assert report["defects"] == []


# --- canary: forbidden markers ---

@pytest.mark.parametrize(
    "marker",
    ["{{ placeholder }}", "TODO"],
)
def test_forbidden_marker_is_rejected(tmp_path: Path, marker: str):
    p = _write(tmp_path, "bad.txt", f"Hello\n{marker}\nworld\n")
    result = run_gate(str(p))
    assert result.returncode == 1, result.stdout + result.stderr
    assert str(p) in (result.stdout + result.stderr)


def test_placeholder_jinja_marker_rejected(tmp_path: Path):
    # explicit canary from spec: {{ placeholder }}
    p = _write(tmp_path, "bad.txt", "prefix {{ placeholder }} suffix")
    result = run_gate(str(p))
    assert result.returncode == 1, result.stdout + result.stderr


def test_todo_marker_rejected(tmp_path: Path):
    p = _write(tmp_path, "bad.md", "# Title\n\nTODO fill this in\n")
    result = run_gate(str(p))
    assert result.returncode == 1, result.stdout + result.stderr


# --- canary: empty file ---

def test_empty_file_is_rejected(tmp_path: Path):
    p = _write(tmp_path, "empty.txt", "")
    result = run_gate(str(p))
    assert result.returncode == 1, result.stdout + result.stderr


def test_whitespace_only_file_is_rejected(tmp_path: Path):
    p = _write(tmp_path, "blank.md", "   \n\n\t  \n")
    result = run_gate(str(p))
    assert result.returncode == 1, result.stdout + result.stderr


# --- XLIFF canaries ---

def _minimal_xliff(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<xliff version="1.2" xmlns="urn:oasis:names:tc:xliff:document:1.2">\n'
        '  <file source-language="en" target-language="zh" datatype="plaintext" original="t.txt">\n'
        "    <body>\n"
        f"{body}\n"
        "    </body>\n"
        "  </file>\n"
        "</xliff>\n"
    )


def test_xliff_empty_source_is_rejected(tmp_path: Path):
    content = _minimal_xliff(
        '      <trans-unit id="1">\n'
        "        <source>   </source>\n"
        "        <target>ok</target>\n"
        "      </trans-unit>"
    )
    p = _write(tmp_path, "empty_source.xliff", content)
    result = run_gate(str(p))
    assert result.returncode == 1, result.stdout + result.stderr
    combined = result.stdout + result.stderr
    assert "empty" in combined.lower() or "source" in combined.lower()


def test_xliff_duplicate_id_is_rejected(tmp_path: Path):
    content = _minimal_xliff(
        '      <trans-unit id="1">\n'
        "        <source>Hello</source>\n"
        "      </trans-unit>\n"
        '      <trans-unit id="1">\n'
        "        <source>World</source>\n"
        "      </trans-unit>"
    )
    p = _write(tmp_path, "dup_id.xlf", content)
    result = run_gate(str(p))
    assert result.returncode == 1, result.stdout + result.stderr
    combined = result.stdout + result.stderr
    assert "duplicate" in combined.lower()


def test_xliff_unpaired_bx_ex_is_rejected(tmp_path: Path):
    content = _minimal_xliff(
        '      <trans-unit id="1">\n'
        '        <source>Hello <g id="g1"><bx id="b1"/>world</g></source>\n'
        "      </trans-unit>"
    )
    p = _write(tmp_path, "unpaired.xliff", content)
    result = run_gate(str(p))
    assert result.returncode == 1, result.stdout + result.stderr
    combined = result.stdout + result.stderr
    assert "bx" in combined.lower() or "balance" in combined.lower() or "unbalanced" in combined.lower()


def test_valid_minimal_xliff_is_clean(tmp_path: Path):
    content = _minimal_xliff(
        '      <trans-unit id="1">\n'
        "        <source>Hello</source>\n"
        "        <target>你好</target>\n"
        "      </trans-unit>\n"
        '      <trans-unit id="2">\n'
        "        <source>World</source>\n"
        "        <target>世界</target>\n"
        "      </trans-unit>"
    )
    p = _write(tmp_path, "ok.xliff", content)
    result = run_gate(str(p), "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["defects"] == []
    assert report["files"] == 1


def test_valid_xliff_with_balanced_inline_tags_is_clean(tmp_path: Path):
    content = _minimal_xliff(
        '      <trans-unit id="1">\n'
        '        <source>Hello <g id="g1"><bx id="b1"/>world<ex id="b1"/></g></source>\n'
        "      </trans-unit>"
    )
    p = _write(tmp_path, "balanced.xlf", content)
    result = run_gate(str(p))
    assert result.returncode == 0, result.stdout + result.stderr


# --- structural / usage errors -> exit 2 ---

def test_nonexistent_file_returns_exit_2():
    missing = REPO_ROOT / "tests" / "fixtures" / "no_such_file_opp.txt"
    result = run_gate(str(missing))
    assert result.returncode == 2, result.stdout + result.stderr


def test_no_args_returns_exit_2():
    result = run_gate()
    assert result.returncode == 2, result.stdout + result.stderr


def test_json_output_shape_on_clean(tmp_path: Path):
    p = _write(tmp_path, "ok.txt", "clean content")
    result = run_gate(str(p), "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert set(report.keys()) == {"defects", "files"}
    assert isinstance(report["defects"], list)
    assert report["files"] == 1
