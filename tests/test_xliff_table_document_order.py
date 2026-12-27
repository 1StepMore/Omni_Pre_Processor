"""OPP#228: table-cell XLIFF units must be emitted in document order.

Pre-fix, ``XLIFFFileGenerator.from_extraction_result`` appended every table
cell after ALL paragraph units, so a flat read of the XLIFF source (which is
what the blind review saw) showed the table detached at the end of the
document, far from the section it belongs to. These tests pin the interleaved
order: table cells sit between the paragraphs that surround the table.

The per-cell unit model itself is unchanged (one trans-unit per cell, resname
``table_{t}_r{r}_c{c}``); only the emission order moves to document order.
"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document

from opp.extractors.docx import DOCXExtractor
from opp.markdown.generator import MarkdownGenerator
from opp.xliff import XLIFFFileGenerator


def _resnames_in_order(xliff_bytes: bytes) -> list[str]:
    return [
        r.decode("utf-8")
        for r in re.findall(rb'resname="([^"]+)"', xliff_bytes)
    ]


def _generate(result, tmp_path: Path) -> bytes:
    out = tmp_path / "out.xlf"
    XLIFFFileGenerator.from_extraction_result(result, "en", "zh").write_to_file(out)
    return out.read_bytes()


def _docx_with_table_between_paragraphs(tmp_path: Path) -> Path:
    doc = Document()
    doc.add_paragraph("Before table")
    table = doc.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "H1"
    table.rows[0].cells[1].text = "H2"
    table.rows[1].cells[0].text = "D1"
    table.rows[1].cells[1].text = "D2"
    doc.add_paragraph("After table")
    path = tmp_path / "order.docx"
    doc.save(str(path))
    return path


def test_table_cells_emitted_between_surrounding_paragraphs(tmp_path: Path):
    result = DOCXExtractor().extract(_docx_with_table_between_paragraphs(tmp_path))
    resnames = _resnames_in_order(_generate(result, tmp_path))

    assert resnames == [
        "para_index_0",  # Before table
        "table_0_r0_c0",
        "table_0_r0_c1",
        "table_0_r1_c0",
        "table_0_r1_c1",
        "para_index_1",  # After table
    ]


def test_flat_xliff_source_read_keeps_table_in_reading_order(tmp_path: Path):
    import xml.etree.ElementTree as ET

    result = DOCXExtractor().extract(_docx_with_table_between_paragraphs(tmp_path))
    root = ET.fromstring(_generate(result, tmp_path))
    sources = [
        "".join(elem.itertext())
        for elem in root.iter()
        if elem.tag.endswith("source")
    ]

    before = sources.index("Before table")
    header = sources.index("H1")
    after = sources.index("After table")
    assert before < header < after, (
        f"table not in reading order: {sources}"
    )


def test_markdown_still_keeps_the_table_structure(tmp_path: Path):
    """Guard: the markdown path (the format with real table structure) is intact."""
    result = DOCXExtractor().extract(_docx_with_table_between_paragraphs(tmp_path))
    md = MarkdownGenerator().generate(result)

    assert "| H1 | H2 |" in md
    assert "| D1 | D2 |" in md
    assert md.index("Before table") < md.index("| H1 | H2 |") < md.index("After table")
