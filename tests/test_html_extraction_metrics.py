"""OPP#181: extraction choice is made by measurable metrics.

The old gate in ``check_quality`` counted navigation words, compared a
text ratio against 0.5 and rejected short output against a 100/500
length pair. Every one of those numbers was a preference dressed up as
a check: a legitimate one-page document could fail it, and a bad
extraction could pass it.

These tests pin the replacement contract:

* ``check_quality`` only rejects output that is empty after ``strip``.
* ``compare_extractions`` ranks candidates on link retention, then body
  characters, then paragraphs.
* A full tie keeps the first candidate in call order and reports
  ``tie`` as the reason.
"""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import patch

from opp.extractors.html.markdown_converter import (
    LINK_RETENTION_TOLERANCE,
    check_quality,
    compare_extractions,
    select_extraction,
)

SOURCE_WITH_LINKS = (
    "<html><body><p>Source body.</p>"
    '<a href="/a">A</a><a href="/b">B</a><a href="/c">C</a>'
    "</body></html>"
)


class TestCheckQualityIsFactOnly:
    def test_empty_output_is_unusable(self):
        assert check_quality("", SOURCE_WITH_LINKS) == (False, "empty output")

    def test_whitespace_only_output_is_unusable(self):
        assert check_quality("  \n\t ", SOURCE_WITH_LINKS) == (
            False,
            "empty output",
        )

    def test_navigation_words_no_longer_fail_a_candidate(self):
        text = "<p>sidebar navigation footer menu header nav- item</p>"
        assert check_quality(text, SOURCE_WITH_LINKS) == (True, "ok")

    def test_short_output_no_longer_fails_a_candidate(self):
        # The old 100-char floor rejected this even though it is real text.
        assert check_quality("<p>Hi.</p>", "<p>" + "x" * 600 + "</p>") == (
            True,
            "ok",
        )


class TestCompareExtractions:
    def test_better_link_retention_wins_despite_fewer_characters(self):
        with_links = (
            "<p>tiny</p>"
            '<a href="/a">A</a><a href="/b">B</a><a href="/c">C</a>'
        )
        without_links = "<p>" + "x" * 1000 + "</p>"

        winner, metrics = compare_extractions(
            {"with_links": with_links, "without_links": without_links},
            SOURCE_WITH_LINKS,
        )

        assert winner == "with_links"
        assert metrics["with_links"]["link_retention"] == 1.0
        assert metrics["without_links"]["link_retention"] == 0.0
        assert (
            metrics["without_links"]["body_chars"]
            > metrics["with_links"]["body_chars"]
        )

    def test_link_difference_inside_tolerance_falls_through_to_body_chars(self):
        source = "".join(f'<a href="/{i}">L</a>' for i in range(100))
        almost_all = (
            "".join(f'<a href="/{i}">L</a>' for i in range(97))
            + "<p>short</p>"
        )
        all_links_fewer_chars = (
            "".join(f'<a href="/{i}">L</a>' for i in range(100))
            + "<p>x</p>"
        )

        winner, metrics = compare_extractions(
            {"almost_all": almost_all, "all_links": all_links_fewer_chars},
            source,
        )

        gap = (
            metrics["all_links"]["link_retention"]
            - metrics["almost_all"]["link_retention"]
        )
        assert 0.0 < gap <= LINK_RETENTION_TOLERANCE
        # Inside the band the link count is not allowed to decide.
        assert winner == "almost_all"
        assert (
            metrics["almost_all"]["body_chars"]
            > metrics["all_links"]["body_chars"]
        )

    def test_more_body_characters_wins_when_links_tie(self):
        source = "<p>Source.</p>"
        short = "<p>one</p>"
        long = "<p>one</p><p>two</p><p>three</p>"

        winner, metrics = compare_extractions(
            {"short": short, "long": long}, source
        )

        assert winner == "long"
        assert metrics["short"]["link_retention"] == metrics["long"][
            "link_retention"
        ]

    def test_more_paragraphs_wins_when_chars_and_links_tie(self):
        source = "<p>Source.</p>"
        one_block = "<p>abc</p>"
        two_blocks = "<p>a</p><p>bc</p>"

        winner, metrics = compare_extractions(
            {"one_block": one_block, "two_blocks": two_blocks}, source
        )

        assert winner == "two_blocks"
        assert (
            metrics["one_block"]["body_chars"]
            == metrics["two_blocks"]["body_chars"]
        )
        assert (
            metrics["two_blocks"]["paragraphs"]
            > metrics["one_block"]["paragraphs"]
        )

    def test_full_tie_keeps_call_order_and_reports_tie(self):
        identical = "<p>same text</p><p>second block</p>"
        candidates = {"first": identical, "second": identical}

        winner, metrics = compare_extractions(
            candidates, "<p>Source.</p>"
        )
        tied_winner, _, reason = select_extraction(
            candidates, "<p>Source.</p>"
        )

        assert winner == "first"
        assert tied_winner == "first"
        assert reason == "tie"
        assert metrics["first"] == metrics["second"]


LIMITED_HTML = """<html>
<head><title>Metrics</title></head>
<body>
<h1>Readability candidate</h1>
<p>Short.</p>
<a href="/a">A</a><a href="/b">B</a><a href="/c">C</a>
</body>
</html>"""


class TestDecisionLog:
    """The choice is written to the existing structured logger."""

    def _extract_with_candidates(
        self,
        tmp_path: Path,
        monkeypatch,
        readability_text: str,
        docling_text: str,
        caplog,
    ):
        from opp.extractors import html as html_mod
        from opp.extractors.html import HTMLExtractor

        page = tmp_path / "page.html"
        page.write_text(LIMITED_HTML, encoding="utf-8")

        monkeypatch.setattr(html_mod, "DOCLING_AVAILABLE", True)
        monkeypatch.setattr(
            HTMLExtractor,
            "_extract_with_readability",
            lambda self, content, warnings=None: readability_text,
        )
        monkeypatch.setattr(
            HTMLExtractor,
            "_extract_with_docling",
            lambda self, content: docling_text,
        )

        with (
            caplog.at_level(logging.INFO, logger="opp"),
            patch.object(
                HTMLExtractor, "_get_tool_choice", lambda self: "simple"
            ),
        ):
            result = HTMLExtractor().extract(page)
        return result

    def test_decision_fields_are_logged_for_the_winner(
        self, tmp_path, monkeypatch, caplog
    ):
        result = self._extract_with_candidates(
            tmp_path,
            monkeypatch,
            readability_text="<p>Short.</p>",
            docling_text=(
                "<p>Long docling paragraph with far more body text.</p>"
                "<p>And a second block.</p>"
            ),
            caplog=caplog,
        )

        decisions = [
            record
            for record in caplog.records
            if record.getMessage() == "html_extraction_decision"
        ]
        assert len(decisions) == 1
        decision = decisions[0]
        assert decision.chosen == "docling"
        assert decision.reason == "body_chars"
        assert set(decision.metrics) == {"readability", "docling"}
        assert any("按确定性指标选择docling" in w for w in result.warnings)

    def test_full_tie_is_logged_as_tie(
        self, tmp_path, monkeypatch, caplog
    ):
        same = "<p>identical candidate text</p>"
        result = self._extract_with_candidates(
            tmp_path,
            monkeypatch,
            readability_text=same,
            docling_text=same,
            caplog=caplog,
        )

        decisions = [
            record
            for record in caplog.records
            if record.getMessage() == "html_extraction_decision"
        ]
        assert len(decisions) == 1
        assert decisions[0].chosen == "readability"
        assert decisions[0].reason == "tie"
        # Call order decides, so there is no engine switch to warn about.
        assert not any("按确定性指标选择" in w for w in result.warnings)
