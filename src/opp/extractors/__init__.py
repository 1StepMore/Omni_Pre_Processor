"""Extractors. 导出是惰性的 —— 导入本包不应拖进 pandas/pptx/docx 等重依赖。"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

# 基类是轻的，保留 eager（子类都要继承它）
from opp.extractors.base import ExtractorBase

_EXPORTS: dict[str, str] = {
    "DOCXExtractor": "opp.extractors.docx",
    "EPUBExtractor": "opp.extractors.epub",
    "HTMLExtractor": "opp.extractors.html",
    "JSONExtractor": "opp.extractors.json",
    "PDFExtractor": "opp.extractors.pdf",
    "PDF2HTMLExtractor": "opp.extractors.pdf2html",
    "PPTXExtractor": "opp.extractors.pptx",
    "XLSXExtractor": "opp.extractors.xlsx",
    "CSVExtractor": "opp.extractors.csv",
    "XMLExtractor": "opp.extractors.xml",
    "EmailExtractor": "opp.extractors.email",
    "ImageOCRExtractor": "opp.extractors.image_ocr",
    "AudioExtractor": "opp.extractors.audio",
    "VideoExtractor": "opp.extractors.video",
    "YouTubeExtractor": "opp.extractors.youtube",
    "IPYNBExtractor": "opp.extractors.ipynb",
}

__all__ = ["ExtractorBase", *_EXPORTS]

if TYPE_CHECKING:  # 让 mypy / IDE 仍能解析
    # 冗余别名 = 显式 re-export，ruff F401 不会误报未使用。
    from opp.extractors.audio import AudioExtractor as AudioExtractor
    from opp.extractors.csv import CSVExtractor as CSVExtractor
    from opp.extractors.docx import DOCXExtractor as DOCXExtractor
    from opp.extractors.email import EmailExtractor as EmailExtractor
    from opp.extractors.epub import EPUBExtractor as EPUBExtractor
    from opp.extractors.html import HTMLExtractor as HTMLExtractor
    from opp.extractors.image_ocr import ImageOCRExtractor as ImageOCRExtractor
    from opp.extractors.ipynb import IPYNBExtractor as IPYNBExtractor
    from opp.extractors.json import JSONExtractor as JSONExtractor
    from opp.extractors.pdf import PDFExtractor as PDFExtractor
    from opp.extractors.pdf2html import PDF2HTMLExtractor as PDF2HTMLExtractor
    from opp.extractors.pptx import PPTXExtractor as PPTXExtractor
    from opp.extractors.video import VideoExtractor as VideoExtractor
    from opp.extractors.xlsx import XLSXExtractor as XLSXExtractor
    from opp.extractors.xml import XMLExtractor as XMLExtractor
    from opp.extractors.youtube import YouTubeExtractor as YouTubeExtractor


def __getattr__(name: str):
    mod = _EXPORTS.get(name)
    if mod is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(mod), name)
    globals()[name] = value  # 缓存，二次访问走 dict
    return value


def __dir__():
    return sorted(__all__)
