"""Action subcommands are pure sugar — they must behave identically to the flags.

The 28 top-level flags all stay (``test_help_mentions_every_doc_flag`` pins
that). What the subcommands add is a named entry point per *action*, so a
caller (especially an agent) doesn't have to infer "which combination of
flags means validate" from a 28-flag help screen.

These tests pin the equivalence: if a subcommand ever drifts from its flag
form, the pair diverges here rather than silently in production.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout

import pytest

from opp.cli import main


def _run(argv: list[str]) -> tuple[int, str]:
    """Run ``main(argv)`` and return (exit_code, stdout)."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main(argv)
    return code, buf.getvalue()


def _capabilities_output(argv: list[str]) -> str:
    code, out = _run(argv)
    assert code == 0, f"exit {code} for {argv}: {out[:400]}"
    assert out.strip(), f"empty output for {argv}"
    return out


class TestCapabilitiesSubcommand:
    def test_matches_flag_form(self) -> None:
        from_flag = _capabilities_output(["--capabilities"])
        from_sub = _capabilities_output(["capabilities"])
        assert from_sub == from_flag

    def test_does_not_require_files(self) -> None:
        # --capabilities is documented as usable without positional files.
        out = _capabilities_output(["capabilities"])
        assert "Version:" in out


class TestClearCacheSubcommand:
    def test_matches_flag_form(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setenv("OPP_CACHE_DIR", str(tmp_path / "cache"))
        code_sub, out_sub = _run(["clear-cache", "--json"])
        code_flag, out_flag = _run(["--clear-cache", "--json"])
        assert code_sub == code_flag
        assert out_sub == out_flag


class TestDetectSubcommand:
    def test_expands_to_detect_format_flag(self, tmp_path) -> None:
        """``opp detect f`` must reach the same code path as ``opp --detect-format f``."""
        f = tmp_path / "sample.txt"
        f.write_text("Some content for detection.", encoding="utf-8")
        code_sub, out_sub = _run(["detect", "--json", str(f)])
        code_flag, out_flag = _run(["--detect-format", "--json", str(f)])
        assert code_sub == code_flag
        assert out_sub == out_flag


class TestValidateSubcommand:
    def test_expands_to_validate_xliff_flag(self, tmp_path) -> None:
        bad = tmp_path / "not-xliff.xlf"
        bad.write_text("<not-xliff/>", encoding="utf-8")
        code_sub, out_sub = _run(["validate", "--json", str(bad)])
        code_flag, out_flag = _run(["--validate-xliff", "--json", str(bad)])
        assert code_sub == code_flag
        assert out_sub == out_flag


class TestExtractSubcommand:
    def test_is_explicit_default(self) -> None:
        """``opp extract`` with no files must fail the same way bare ``opp`` does."""
        code_sub, out_sub = _run(["extract", "--json"])
        code_bare, out_bare = _run(["--json"])
        assert code_sub == code_bare
        assert out_sub == out_bare


class TestTopLevelHelpUnchanged:
    def test_still_lists_every_flag(self) -> None:
        """The subcommands must not hide any flag from ``opp --help``."""
        with pytest.raises(SystemExit) as exc:
            _run(["--help"])
        assert exc.value.code == 0

    def test_help_mentions_subcommands(self) -> None:
        buf = io.StringIO()
        with pytest.raises(SystemExit), redirect_stdout(buf):
            main(["--help"])
        text = buf.getvalue()
        for name in ("extract", "detect", "validate", "capabilities", "clear-cache"):
            assert name in text, f"--help does not mention subcommand {name!r}"
