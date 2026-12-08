"""OPP - Omni Pre-Processor: Document content extraction package."""

from importlib import import_module
from typing import TYPE_CHECKING

try:
    from importlib.metadata import version as _v
    __version__ = _v("omni-pre-processor")
except Exception:  # expected — package metadata unavailable, hardcoded fallback
    __version__ = "0.10.0"

# OPP#188: 重导出一律惰性 —— import opp（以及 import opp.cli）不应拖进
# pandas/pptx/docx/translate-toolkit。基类是轻的，保留 eager。
from opp.extractors.base import ExtractorBase
from opp.utils.dataclasses import (
    DocumentMetadata,
    ExtractionResult,
    ImageData,
    ParagraphData,
    SlideData,
    TableData,
)

_EXPORTS: dict[str, str] = {
    "DOCXExtractor": "opp.extractors.docx",
    "PPTXExtractor": "opp.extractors.pptx",
    "PDFExtractor": "opp.extractors.pdf",
    "MarkdownGenerator": "opp.markdown",
    "XLIFFFileGenerator": "opp.xliff",
    "XLIFFValidator": "opp.xliff",
    "XLIFFTransUnit": "opp.xliff",
    "XLIFFFileAttributes": "opp.xliff",
    "XLIFFUnitState": "opp.xliff",
}

__all__ = [
    "DOCXExtractor",
    "PPTXExtractor",
    "PDFExtractor",
    "ExtractorBase",
    "MarkdownGenerator",
    "DocumentMetadata",
    "ExtractionResult",
    "ImageData",
    "ParagraphData",
    "SlideData",
    "TableData",
    "XLIFFFileGenerator",
    "XLIFFValidator",
    "XLIFFTransUnit",
    "XLIFFFileAttributes",
    "XLIFFUnitState",
]

if TYPE_CHECKING:  # 让 mypy / IDE 仍能解析
    # 冗余别名 = 显式 re-export，ruff F401 不会误报未使用。
    from opp.extractors.docx import DOCXExtractor as DOCXExtractor
    from opp.extractors.pdf import PDFExtractor as PDFExtractor
    from opp.extractors.pptx import PPTXExtractor as PPTXExtractor
    from opp.markdown import MarkdownGenerator as MarkdownGenerator
    from opp.xliff import XLIFFFileAttributes as XLIFFFileAttributes
    from opp.xliff import XLIFFFileGenerator as XLIFFFileGenerator
    from opp.xliff import XLIFFTransUnit as XLIFFTransUnit
    from opp.xliff import XLIFFUnitState as XLIFFUnitState
    from opp.xliff import XLIFFValidator as XLIFFValidator


def __getattr__(name: str):
    mod = _EXPORTS.get(name)
    if mod is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(mod), name)
    globals()[name] = value  # 缓存，二次访问走 dict
    return value


def __dir__():
    return sorted(__all__)
