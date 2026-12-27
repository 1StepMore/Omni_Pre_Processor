"""OPP#228: DOCX automatic list numbering (``w:numPr``) must survive extraction.

Word does not store the visible list prefix in the run text: a numbered
paragraph only references ``w:numId`` + ``w:ilvl`` and the layout engine
generates the prefix (``一、`` / ``（一）`` / ``2.``) from
``word/numbering.xml``. Reading ``w:t`` alone therefore drops it, so extracted
text lost the numbering sequence (e.g. the haier sample started at 「二、」 and
had 「（二）」 without 「（一）」).

These tests drive the real ``DOCXExtractor`` on a synthetic DOCX whose
``numbering.xml`` is the only source of the prefixes.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from opp.extractors.docx import DOCXExtractor
from opp.markdown.generator import MarkdownGenerator

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

# Three single-level lists: chineseCounting 一、; chineseCounting （一）;
# decimal starting at 2 -> 2、 (mirrors the haier ``w:lvlText``).
_NUMBERING_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    f'<w:numbering xmlns:w="{_W_NS}">'
    '<w:abstractNum w:abstractNumId="0">'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/>'
    '<w:numFmt w:val="chineseCounting"/><w:lvlText w:val="%1、"/>'
    "</w:lvl></w:abstractNum>"
    '<w:abstractNum w:abstractNumId="1">'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/>'
    '<w:numFmt w:val="chineseCounting"/><w:lvlText w:val="（%1）"/>'
    "</w:lvl></w:abstractNum>"
    '<w:abstractNum w:abstractNumId="2">'
    '<w:lvl w:ilvl="0"><w:start w:val="2"/>'
    '<w:numFmt w:val="decimal"/><w:lvlText w:val="%1、"/>'
    "</w:lvl></w:abstractNum>"
    '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    '<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
    '<w:num w:numId="3"><w:abstractNumId w:val="2"/></w:num>'
    "</w:numbering>"
)


def _add_numpr(paragraph, num_id: int, ilvl: int = 0) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    num_pr = OxmlElement("w:numPr")
    ilvl_el = OxmlElement("w:ilvl")
    ilvl_el.set(qn("w:val"), str(ilvl))
    num_id_el = OxmlElement("w:numId")
    num_id_el.set(qn("w:val"), str(num_id))
    num_pr.append(ilvl_el)
    num_pr.append(num_id_el)
    p_pr.append(num_pr)


def _write_numbering(path: Path, numbering_xml: str) -> None:
    with zipfile.ZipFile(path) as zf:
        items = {name: zf.read(name) for name in zf.namelist()}
    items["word/numbering.xml"] = numbering_xml.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in items.items():
            zf.writestr(name, data)


def _numbered_docx(tmp_path: Path) -> Path:
    doc = Document()
    _add_numpr(doc.add_paragraph("First item"), 1)
    _add_numpr(doc.add_paragraph("Second item"), 1)
    doc.add_paragraph("Plain paragraph")
    _add_numpr(doc.add_paragraph("Step one"), 2)
    _add_numpr(doc.add_paragraph("Step two"), 2)
    _add_numpr(doc.add_paragraph("Late item"), 3)
    path = tmp_path / "numbered.docx"
    doc.save(str(path))
    _write_numbering(path, _NUMBERING_XML)
    return path


def test_auto_numbered_paragraphs_keep_their_prefix(tmp_path: Path):
    result = DOCXExtractor().extract(_numbered_docx(tmp_path))
    texts = [p.text for p in result.paragraphs]

    # Counter increments within one list.
    assert "一、First item" in texts
    assert "二、Second item" in texts
    # Each list owns its own counter.
    assert "（一）Step one" in texts
    assert "（二）Step two" in texts
    # ``w:start`` is honoured.
    assert "2、Late item" in texts
    # A plain paragraph is untouched.
    assert "Plain paragraph" in texts


def test_auto_number_prefix_also_reaches_the_markdown(tmp_path: Path):
    result = DOCXExtractor().extract(_numbered_docx(tmp_path))
    md = MarkdownGenerator().generate(result)

    assert "一、First item" in md
    assert "（一）Step one" in md
    assert "2、Late item" in md
