"""HTML-to-Markdown conversion and content extraction utilities.

Handles the conversion pipeline: readability/docling extraction →
markdownify conversion → table fixup → structural cleanup.
Used by HTMLExtractor for the ``extract()`` text processing steps.
"""

import re
from html import unescape
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from opp.logger import logger

# ── Optional dependencies ──────────────────────────────────────────

try:
    from markdownify import MarkdownConverter

    MARKDOWNIFY_AVAILABLE = True
except ImportError:
    MARKDOWNIFY_AVAILABLE = False

try:
    from readability import readability

    READABILITY_AVAILABLE = True
except ImportError:
    READABILITY_AVAILABLE = False

try:
    from docling.core.processor.html_processor import HtmlPageProcessor
    from docling.datamodel.document import DoclingDocument

    DOCLING_AVAILABLE = True
except ImportError:
    DOCLING_AVAILABLE = False

# ── Module-level regex patterns ────────────────────────────────────

_RE_MARKDOWN_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)({[^}]*})?")
_RE_TAG = re.compile(r"<[^>]*>")
_RE_SCRIPT_TAG = re.compile(r"<script[^>]*>.*?</script>", re.DOTALL | re.IGNORECASE)
_RE_STYLE_TAG = re.compile(r"<style[^>]*>.*?</style>", re.DOTALL | re.IGNORECASE)
_STRUCTURE_HTML_TAGS = re.compile(
    r"^<\s*(?:/?html|/?head|/?body|!doctype\s+html)(?:\s[^>]*)?\s*>$",
    re.IGNORECASE,
)


def _strip_structural_html_tags(md_text: str) -> str:
    """Remove lines that are bare structural HTML tags like ``<html>``, ``</body>``, etc."""
    return "\n".join(
        line
        for line in md_text.splitlines()
        if not _STRUCTURE_HTML_TAGS.match(line.strip())
    )


# ── Markdownify converter subclass ─────────────────────────────────

if MARKDOWNIFY_AVAILABLE:

    class _HTMLMarkdownConverter(MarkdownConverter):
        """Custom markdownify converter tailored for OPP extraction."""

        def __init__(self, **options: Any) -> None:
            options.setdefault("heading_style", "atx")
            options.setdefault("bullets", "-")
            options.setdefault("strip", ["script", "style"])
            super().__init__(**options)

        def convert_img(
            self,
            el: Any,
            _text: Any,
            _convert_as_inline: bool = False,
            **_kwargs: Any,
        ) -> str:
            alt = el.get("alt", "") or ""
            src = el.get("src", "") or el.get("data-src", "") or ""
            title = el.get("title", "") or ""
            title_part = f' "{title}"' if title else ""
            alt_clean = alt.replace("\n", " ")
            if src.startswith("data:") and not self.options.get(
                "keep_data_uris", False
            ):
                src = src.split(",")[0] + "..."
            return f"![{alt_clean}]({src}{title_part})"

else:
    _HTMLMarkdownConverter = None


# ── Content extraction functions ───────────────────────────────────

def has_extractable_text(html_fragment: str) -> bool:
    """True when the fragment carries any non-whitespace text.

    Needed because an extractor can return markup that is non-empty as a
    string while containing nothing to extract — readability's "not enough
    content to be readable" verdict is ``<body id="readabilityBody"></body>``,
    not ``""``.

    Tags and entities are stripped rather than parsed: this runs on every
    HTML extraction, so building a DOM here would double the parse cost of
    the large-document path (and blow the throughput floor in
    ``test_large_file_performance``). ``&nbsp;`` and friends unescape to
    whitespace, which ``str.strip()`` removes.
    """
    if not html_fragment.strip():
        return False
    return bool(unescape(_RE_TAG.sub(" ", html_fragment)).strip())


def extract_with_readability(html_content: str) -> str:
    """Extract readable content using the readability library.

    Falls back to ``strip_scripts_and_styles()`` if readability is
    not installed, raises, or returns nothing to extract.
    """
    if not READABILITY_AVAILABLE:
        return strip_scripts_and_styles(html_content)

    try:
        doc = readability.Document(html_content)
        summary = doc.summary()  # Return raw HTML for markdownify conversion
    except Exception as e:
        logger.debug(f"Readability extraction failed: {e}")
        return strip_scripts_and_styles(html_content)

    # readability scores the document and hands back an EMPTY <body> when it
    # judges the content too thin to count as readable prose. That is not a
    # failure, but it is also not the document: accepting it yields
    # paragraphs=[] and content='' while the caller reports success, so the
    # text is silently lost. Small-but-real inputs hit this constantly —
    # PDF2HTMLExtractor routes every page through here, so a one-page PDF
    # loses its entire body. Fall back to the raw document, which is the same
    # contract the not-installed and raised branches above already honour.
    if not has_extractable_text(summary):
        logger.debug(
            "readability returned no extractable text, using raw HTML instead"
        )
        return strip_scripts_and_styles(html_content)

    return summary


def extract_with_docling(html_content: str) -> str:
    """Extract content using the docling (AI) HTML processor.

    Returns an empty string if docling is unavailable or fails.
    """
    if not DOCLING_AVAILABLE:
        return ""

    try:
        processor = HtmlPageProcessor()
        result = processor.process(html_content)
        if isinstance(result, DoclingDocument):
            return result.export_to_markdown()
        return str(result)
    except Exception as e:
        logger.debug(f"Docling extraction failed: {e}")
        return ""


def extract_text_from_tree(tree: Any) -> str:
    """Extract plain text from an lxml/BeautifulSoup tree, removing scripts and styles."""
    for elem in tree.findall(".//script"):
        elem.getparent().remove(elem)
    for elem in tree.findall(".//style"):
        elem.getparent().remove(elem)

    text_parts = []
    for elem in tree.iter():
        if elem.tag in (
            "p",
            "div",
            "span",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "article",
            "section",
            "br",
        ):
            if elem.text:
                text_parts.append(elem.text)
            if elem.tail:
                text_parts.append(elem.tail)
    return "\n".join(text_parts)


def strip_scripts_and_styles(html_content: str) -> str:
    """Remove ``<script>`` and ``<style>`` tags and their content."""
    result = _RE_SCRIPT_TAG.sub("", html_content)
    result = _RE_STYLE_TAG.sub("", result)
    return result


def check_quality(extracted_text: str, original_html: str) -> tuple[bool, str]:
    """Usability test: only a fact may fail a candidate.

    The former heuristics (navigation-word count, text-ratio floor,
    short-output floor) are gone (OPP#181): each was a hand-picked
    constant that decided by taste. What remains is the one property
    that is true or false without a threshold -- output with nothing
    left after ``strip()`` carries no text.

    ``original_html`` is kept for call-site compatibility; a comparison
    against the source lives in :func:`compare_extractions`, not here.
    """
    if not extracted_text or not extracted_text.strip():
        return False, "empty output"
    return True, "ok"


# ── Deterministic candidate comparison (OPP#181) ──────────────────
#
# "Which extraction is better" is now measured, not guessed: every
# candidate is scored on counts taken from the text itself, and the
# winner is the one that keeps more of what the source carries.

# Link-retention band. Link counts are small integers, so one nav/footer
# anchor can move the ratio by several percent on a short page. Inside
# 0.05 the difference cannot be told apart from that kind of single-link
# noise, so it is not allowed to pick the whole document; the comparison
# falls through to body characters, which is what actually tracks lost
# prose. Outside the band the link signal is real and decides first.
LINK_RETENTION_TOLERANCE = 0.05

_RE_BLOCK_BOUNDARY = re.compile(
    r"<\s*/?\s*(?:p|div|section|article|h[1-6]|li|tr|br)\b[^>]*>",
    re.IGNORECASE,
)
_RE_HTML_HREF = re.compile(r"<a\b[^>]*\bhref\s*=", re.IGNORECASE)
_RE_MD_LINK = re.compile(r"(?<!!)\[[^\]]*\]\([^)\s]+\)")
_RE_WHITESPACE_RUN = re.compile(r"\s+")

# Ordered by precedence: the first metric whose values are not tied
# decides. Kept as a tuple so ``_rank`` and the decision log cannot drift.
_RANKING_CRITERIA = ("link_retention", "body_chars", "paragraphs")


def _count_links(text: str) -> int:
    """Count links in either extractor's vocabulary.

    readability returns HTML fragments, docling returns Markdown, so
    both ``<a href=...>`` and ``[text](url)`` have to count -- otherwise
    the ratio would compare two different notations and reward the
    format, not the extraction.
    """
    return len(_RE_HTML_HREF.findall(text)) + len(_RE_MD_LINK.findall(text))


def candidate_metrics(
    extracted_text: str, original_html: str
) -> dict[str, float]:
    """Score one candidate on countable facts.

    * ``body_chars`` -- non-whitespace characters of tag-stripped body
      text; markup and styling never count as content.
    * ``paragraphs`` -- non-empty lines once block-level tags become line
      breaks; a proxy for how much block structure survived.
    * ``link_retention`` -- links kept in the candidate divided by links
      in the source, capped at 1.0. ``1.0`` when the source has no links
      (there was nothing to lose, so no candidate loses links).
    """
    plain = unescape(
        _RE_TAG.sub(
            "",
            _RE_BLOCK_BOUNDARY.sub("\n", strip_scripts_and_styles(extracted_text)),
        )
    )
    body_chars = len(_RE_WHITESPACE_RUN.sub("", plain))
    paragraphs = sum(1 for line in plain.splitlines() if line.strip())

    source_links = _count_links(original_html)
    if source_links:
        link_retention = min(1.0, _count_links(extracted_text) / source_links)
    else:
        link_retention = 1.0

    return {
        "body_chars": float(body_chars),
        "paragraphs": float(paragraphs),
        "link_retention": link_retention,
    }


def _pick_better(
    challenger: str,
    challenger_metrics: dict[str, float],
    incumbent: str,
    incumbent_metrics: dict[str, float],
) -> tuple[str, str]:
    """Return ``(winner, criterion)`` for one pairwise comparison.

    Precedence is the declared ranking order: link retention (only
    outside the tolerance band), then body characters, then paragraphs.
    Equal values on all three keep the incumbent, which is the earlier
    candidate in call order.
    """
    link_gap = (
        challenger_metrics["link_retention"]
        - incumbent_metrics["link_retention"]
    )
    if abs(link_gap) > LINK_RETENTION_TOLERANCE:
        if link_gap > 0:
            return challenger, "link_retention"
        return incumbent, "link_retention"

    for criterion in _RANKING_CRITERIA[1:]:
        if challenger_metrics[criterion] > incumbent_metrics[criterion]:
            return challenger, criterion
        if challenger_metrics[criterion] < incumbent_metrics[criterion]:
            return incumbent, criterion

    return incumbent, "tie"


def select_extraction(
    candidates: dict[str, str], original_html: str
) -> tuple[str, dict[str, dict[str, float]], str]:
    """Choose a candidate and report why.

    Returns ``(winner, metrics, reason)`` where ``reason`` is the name of
    the deciding criterion (``link_retention`` / ``body_chars`` /
    ``paragraphs``) or ``tie`` when every metric matched and call order
    broke the tie.

    The comparison is sequential over the dict's insertion order, so
    "call order first" is the tie-break by construction: the incumbent
    is always the earlier candidate and never replaced on equal metrics.
    """
    if not candidates:
        raise ValueError("select_extraction requires at least one candidate")

    metrics = {
        name: candidate_metrics(text, original_html)
        for name, text in candidates.items()
    }
    names = list(candidates)
    winner, reason = names[0], "tie"
    for name in names[1:]:
        winner, reason = _pick_better(
            name, metrics[name], winner, metrics[winner]
        )
    return winner, metrics, reason


def compare_extractions(
    candidates: dict[str, str], original_html: str
) -> tuple[str, dict[str, dict[str, float]]]:
    """Pick the best candidate by measurable metrics, not by thresholds.

    Precedence: link retention (差 > 0.05 才分胜负) → body characters →
    paragraphs. A full tie keeps the first candidate in call order; the
    reason is reported by :func:`select_extraction` for the decision log.

    Returns ``(winning name, per-candidate metrics)``.
    """
    winner, metrics, _reason = select_extraction(candidates, original_html)
    return winner, metrics


# ── Markdown conversion pipeline ───────────────────────────────────

def html_to_markdown(
    html_content: str,
    base_path: Path | None = None,
) -> str:
    """Convert HTML content to Markdown.

    Uses markdownify (if available) then applies table fixup,
    path resolution, and structural tag removal.
    """
    if not MARKDOWNIFY_AVAILABLE:
        return strip_scripts_and_styles(html_content)

    try:
        from .table_extractor import fix_tables

        soup = BeautifulSoup(html_content, "html.parser")
        md_content = _HTMLMarkdownConverter().convert_soup(soup)

        if base_path:
            md_content = resolve_relative_paths(md_content, base_path)

        md_content = fix_tables(md_content)
        md_content = _strip_structural_html_tags(md_content)
        return md_content
    except Exception as e:
        logger.debug(f"Markdown conversion failed: {e}")
        return strip_scripts_and_styles(html_content)


def resolve_relative_paths(md_content: str, base_path: Path) -> str:
    """Resolve relative image paths in markdown to absolute paths."""

    def replace_src(match: Any) -> str:
        alt = match.group(1)
        src = match.group(2)
        title = match.group(3) or ""

        if src.startswith(("http://", "https://", "//", "data:")):
            return match.group(0)

        try:
            img_path = (
                base_path / src if not Path(src).is_absolute() else Path(src)
            )
            resolved = img_path.resolve().as_posix()
            return f"![{alt}]({resolved}{title})"
        except Exception as e:
            logger.debug(f"Path resolution failed for {src}: {e}")
            return match.group(0)

    return _RE_MARKDOWN_IMAGE.sub(replace_src, md_content)
