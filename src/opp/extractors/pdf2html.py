"""PDF to HTML extractor: converts PDF via PyMuPDF, then uses HTMLExtractor.

Used to enable the PDF -> HTML -> XLIFF -> HTML -> PDF pipeline, which
preserves images via the HTML intermediate (fitz base64-encodes images
in the HTML output, and OPP's HTMLExtractor preserves them as
data-trans-unit-id children).
"""
from __future__ import annotations

import base64
import logging
import re
import tempfile
from dataclasses import replace
from pathlib import Path

from bs4 import BeautifulSoup

from opp.detector import FormatType
from opp.extractors.base import ExtractorBase
from opp.extractors.html import HTMLExtractor
from opp.utils.dataclasses import ExtractionResult

_logger = logging.getLogger(__name__)

DEFAULT_PDF2HTML_CSS = """\
@page { size: A4; margin: 0; }
div.page { position: relative; width: 595pt; height: 842pt; page-break-after: always; }
div.page:last-of-type { page-break-after: auto; }
p { margin: 0; }
body { margin: 0; padding: 0; font-family: serif; }
"""


class PDF2HTMLExtractor(ExtractorBase):
    """Extract PDF content by converting to HTML via PyMuPDF, then parsing as HTML.

    This extractor enables exact image backfill for PDFs by routing through
    the HTML pipeline. The fitz-generated HTML has base64-embedded images
    which are preserved as <img> children in the resulting data-trans-unit-id
    nodes. ORF's xliff2html backfill then preserves these during translation.
    """

    def supported_extensions(self) -> list[str]:
        return [".pdf"]

    @staticmethod
    def _fix_text_positions(page_html: str) -> str:
        """Add position:absolute to <p> tags that have top:/left: in style.

        PyMuPDF's page.get_text("html") emits <p style="top:...;left:..."> but
        without position:absolute. Without it, CSS renderers (WeasyPrint, etc.)
        ignore the top/left values and stack all text at the top of the page.
        """
        try:
            soup = BeautifulSoup(page_html, "html.parser")
        except Exception:
            _logger.debug("_fix_text_positions: BeautifulSoup parsing failed, returning original HTML")
            return page_html

        modified = False
        for p_tag in soup.find_all("p"):
            style = p_tag.get("style", "")
            if not style:
                continue
            if "top:" not in style and "left:" not in style:
                continue
            if re.search(r'\bposition\s*:', style):
                continue  # don't override existing position
            p_tag["style"] = f"position:absolute;{style}"
            modified = True

        return str(soup) if modified else page_html

    @staticmethod
    def _fix_image_positions(page_html: str, page, doc) -> str:
        """Strip inaccurate <img> tags from PyMuPDF HTML, rebuild with correct bbox.

        PyMuPDF's ``page.get_text("html")`` emits <img> tags with CSS ``transform: matrix()``
        coordinates from the text-positioning matrix at render time, NOT the actual image bbox.
        This method replaces them with correct axis-aligned positions from ``page.get_image_info()``.
        """
        try:
            soup = BeautifulSoup(page_html, "html.parser")
        except Exception:
            _logger.debug("_fix_image_positions: BeautifulSoup parsing failed, returning original HTML")
            return page_html

        original_imgs = [str(tag) for tag in soup.find_all("img")]
        if not original_imgs:
            return page_html

        # Invariant: the <img> tags are decomposed only once their replacements
        # exist, so every early return below hands back the untouched
        # page_html and a failed fetch costs position accuracy, not images.
        try:
            img_infos = list(page.get_image_info())
            img_entries = list(page.get_images(full=True))
        except Exception as e:
            _logger.warning(
                "Failed to get image info for page: %s; keeping the original "
                "<img> tags instead of dropping them", e,
            )
            return page_html

        if not img_infos or not img_entries:
            _logger.warning(
                "page carries %d <img> tag(s) but PyMuPDF reported %d "
                "image_info / %d image entries; keeping the original tags",
                len(original_imgs), len(img_infos), len(img_entries),
            )
            return page_html

        if len(img_infos) != len(img_entries):
            _logger.warning(
                "image_info count (%d) != image entry count (%d); images "
                "beyond the shorter list keep their original tag",
                len(img_infos), len(img_entries),
            )

        def _fallback(idx: int) -> str:
            return original_imgs[idx] if idx < len(original_imgs) else ""

        corrected_tags: list[str] = []
        for idx in range(len(img_infos)):
            try:
                img_info = img_infos[idx]
                bbox = img_info["bbox"]
                xref = img_entries[idx][0] if idx < len(img_entries) else None
                if xref is None:
                    corrected_tags.append(_fallback(idx))
                    continue

                base_image = doc.extract_image(xref)
                img_bytes = base_image.get("image")
                if not img_bytes:
                    _logger.warning(
                        "image %d yielded no bytes; keeping its original tag", idx,
                    )
                    corrected_tags.append(_fallback(idx))
                    continue
                img_ext = base_image.get("ext", "png")
                mime_type = f"image/{img_ext}"
                b64 = base64.b64encode(img_bytes).decode("ascii")

                # Detect coordinate system from page transformation matrix
                # PyMuPDF's doc.new_page() always uses M.d = -1.0 (top-left page space).
                # When transformation matrix is unavailable, default to top-left
                # (safer for modern PDFs) and log a warning.
                try:
                    tm = page.transformation_matrix
                    is_top_left = hasattr(tm, 'd') and tm.d < 0
                except AttributeError:
                    is_top_left = True
                    _logger.warning(
                        "Could not read page.transformation_matrix.d; "
                        "defaulting to top-left page space"
                    )

                page_h = page.rect.height
                css_left = bbox[0]
                if is_top_left:
                    css_top = bbox[1]
                else:
                    css_top = page_h - bbox[3]
                css_w = bbox[2] - bbox[0]
                css_h = bbox[3] - bbox[1]

                img_tag = (
                    f'<img style="position:absolute;'
                    f'left:{css_left:.1f}pt;top:{css_top:.1f}pt;'
                    f'width:{css_w:.1f}pt;height:{css_h:.1f}pt;" '
                    f'src="data:{mime_type};base64,{b64}">'
                )
                corrected_tags.append(img_tag)
            except Exception as e:
                _logger.warning(
                    "Failed to correct image %d: %s; keeping its original tag", idx, e,
                )
                corrected_tags.append(_fallback(idx))

        for tag in soup.find_all("img"):
            tag.decompose()
        text_html = str(soup)

        if not corrected_tags:
            return page_html
        return text_html + "\n" + "\n".join(t for t in corrected_tags if t)

    def extract(self, input_path: Path, css: str | None = None) -> ExtractionResult:
        input_path = Path(input_path)
        if not input_path.exists():
            raise FileNotFoundError(f"PDF not found: {input_path}")

        try:
            import pymupdf as fitz
        except ImportError:
            raise ImportError(
                "PDF extraction requires PyMuPDF (pymupdf). Install the "
                'optional PDF extra with: pip install "omni-pre-processor[pdf]"'
            ) from None

        # Step 1: Convert PDF -> HTML via PyMuPDF
        with tempfile.TemporaryDirectory() as tmp_dir:
            html_path = Path(tmp_dir) / f"{input_path.stem}.html"
            try:
                doc = fitz.open(str(input_path))
            except Exception as e:
                _logger.debug("fitz.open failed for %s: %s", input_path, e)
                raise RuntimeError(f"Failed to open PDF: {e}")

            style_content = css or DEFAULT_PDF2HTML_CSS
            html_parts = [
                "<!DOCTYPE html>",
                "<html>",
                "<head>",
                '<meta charset="UTF-8">',
                f"<style>{style_content}</style>",
                "</head>",
                "<body>",
            ]
            try:
                pw = doc[0].rect.width
                ph = doc[0].rect.height
            except Exception:
                _logger.debug("Failed to get PDF page dimensions, defaulting to A4")
                pw, ph = 595.0, 842.0

            for page_num in range(len(doc)):
                page = doc[page_num]
                page_raw_html = page.get_text("html")
                page_fixed = self._fix_text_positions(page_raw_html)
                page_fixed = self._fix_image_positions(page_fixed, page, doc)
                html_parts.append(f'<div class="page" style="width:{pw:.0f}pt;height:{ph:.0f}pt;">')
                html_parts.append(page_fixed)
                html_parts.append("</div>")
            html_parts.append("</body></html>")
            doc.close()

            pandoc_html = "\n".join(html_parts)
            html_path.write_text(pandoc_html, encoding="utf-8")

            # Step 2: Parse the HTML via HTMLExtractor to get structured content
            #
            # use_readability=False: the HTML above is machine-generated, not an
            # authored web page, and it wraps each page in <div class="page">.
            # readability keeps exactly one such wrapper and discards the rest,
            # so a multi-page document loses everything after the first page --
            # measured retention is 1/page_count: 100% at one page, 50% at two,
            # 33% at three, 20% at five. On a real three-page document it kept
            # 39% of the text and dropped whole headings including
            # "Technical Specification" and "Conclusion".
            # Tables and images are unaffected either way: they are read from
            # the original HTML, not from readability's output.
            html_extractor = HTMLExtractor(use_readability=False)
            result = html_extractor.extract(html_path)
            # Keep PyMuPDF's positioned markup rather than the data-trans-unit-id variant
            # HTMLExtractor built. This field is what `commands/extract.py` writes
            # out for `opp <pdf> --target-format html`, where absolute positioning
            # and base64 images are the entire point; the annotated form is a
            # translation-backfill artifact and is the wrong thing to display. It
            # also cannot become a translation skeleton, because save_skeleton
            # gates on is_html and format_type stays "pdf" (see below) — the two
            # decisions are coupled, so changing either one needs the other rechecked.
            result.skeleton_html = pandoc_html
            # Source is a PDF: keep metadata.format_type="pdf" so the
            # PDF→XLIFF guard in pipeline.generate_xliff fires. Relabeling
            # to "html" (HTMLExtractor's default) bypasses the guard and
            # lets `opp <pdf> --target-format xlf` write a broken .xlf.
            if result.metadata is not None:
                result.metadata = replace(
                    result.metadata, format_type=FormatType.PDF.value
                )
            return result
