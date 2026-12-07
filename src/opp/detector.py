import zipfile
from enum import Enum
from pathlib import Path
import re

from opp.logger import logger

YOUTUBE_URL_PATTERN = re.compile(
    r"^https?://(www\.)?(youtube\.com|youtu\.be)/(watch\?v=|embed/|shorts/|live/)?[\w-]+"
)


def _is_youtube_url(url: str) -> bool:
    """Check if a URL is a YouTube URL (watch, embed, shorts, or live)."""
    return bool(YOUTUBE_URL_PATTERN.match(url))


class FormatType(Enum):
    DOCX = "docx"
    PPTX = "pptx"
    PDF = "pdf"
    XLSX = "xlsx"
    ODT = "odt"
    CSV = "csv"
    JSON = "json"
    XML = "xml"
    HTML = "html"
    EPUB = "epub"
    EMAIL = "email"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    IPYNB = "ipynb"
    YOUTUBE = "youtube"
    UNKNOWN = "unknown"


_ZIP_FORMAT_TO_TYPE: dict[str, FormatType] = {
    "docx": FormatType.DOCX,
    "pptx": FormatType.PPTX,
    "xlsx": FormatType.XLSX,
    "epub": FormatType.EPUB,
}

# Extensions OPP deliberately refuses. Detection returns UNKNOWN and the
# pipeline surfaces the hint verbatim, so users get an actionable next step
# instead of "No extractor available" / "不支持的文件格式".
#
# Why reject instead of widening ``supported_extensions()`` (issue #174):
# * ``.doc`` is the legacy OLE binary format; python-docx cannot parse it.
# * ``.docm`` / ``.pptm`` are macro-enabled OOXML packages. python-docx /
#   python-pptx reject their content types ("not a Word/PowerPoint file"),
#   and OPP does not want to carry macro payloads through the pipeline.
# * ``.potx`` is a PowerPoint template package; python-pptx rejects its
#   template content type as well.
# * ``.odt`` needs an extractor that does not exist (ODT is not OOXML).
# Accepting any of them would recreate the exact "detected → extraction
# always fails" contract break this issue is about.
UNSUPPORTED_EXTENSIONS: dict[str, str] = {
    ".doc": "旧版 .doc 暂不支持，请另存为 .docx",
    ".docm": "启用宏的 .docm 暂不支持，请另存为 .docx",
    ".potx": "PowerPoint 模板 .potx 暂不支持，请另存为 .pptx",
    ".pptm": "启用宏的 .pptm 暂不支持，请另存为 .pptx",
    ".odt": "ODT 暂不支持，请另存为 .docx",
}

# Suffix → (FormatType, confidence) for formats identified by extension after
# magic-byte sniffing fails. Every entry MUST resolve to a FormatType that
# ``OPPPipeline.extractors`` implements and that extractor MUST list the
# suffix in ``supported_extensions()`` — pinned by
# ``tests/test_format_contract.py``.
EXTENSION_FORMATS: dict[str, tuple[FormatType, float]] = {
    ".pdf": (FormatType.PDF, 0.5),
    ".docx": (FormatType.DOCX, 0.5),
    ".pptx": (FormatType.PPTX, 0.5),
    ".xlsx": (FormatType.XLSX, 1.0),
    ".csv": (FormatType.CSV, 1.0),
    ".tsv": (FormatType.CSV, 1.0),
    ".json": (FormatType.JSON, 1.0),
    ".xml": (FormatType.XML, 1.0),
    ".ipynb": (FormatType.IPYNB, 1.0),
}

EMAIL_EXTENSIONS = (".eml", ".msg")
HTML_EXTENSIONS = (".html", ".htm")
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tiff", ".bmp")


def _disambiguate_zip_format(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if "word/document.xml" in names:
                return "docx"
            if "ppt/presentation.xml" in names:
                return "pptx"
            if "xl/workbook.xml" in names:
                return "xlsx"
            if "META-INF/container.xml" in names:
                if any(n.startswith("OEBPS/") for n in names):
                    return "epub"
                # An ODF container (ODT/ODS/ODP) — no extractor exists, so
                # fall through to UNKNOWN rather than promising ODT.
                return "zip/unknown"
    except (zipfile.BadZipFile, FileNotFoundError, PermissionError):
        pass
    return "zip/unknown"


def detect_format(path: Path | str) -> tuple[FormatType, float]:
    if isinstance(path, str):
        path = Path(path)

    try:
        with open(path, "rb") as f:
            header = f.read(8)
    except FileNotFoundError:
        return (FormatType.UNKNOWN, 0.0)

    # Email containers are identified by extension: a multipart EML/MSG body
    # can itself contain an HTML part, so content sniffing below must not win.
    ext = path.suffix.lower()
    if ext in EMAIL_EXTENSIONS:
        return (FormatType.EMAIL, 1.0)

    # Deliberately unsupported extensions must never reach a concrete
    # FormatType. Checked before ZIP sniffing because .docm/.pptm/.potx are
    # ZIP containers and would otherwise be "disambiguated" into DOCX/PPTX.
    if ext in UNSUPPORTED_EXTENSIONS:
        return (FormatType.UNKNOWN, 0.0)

    if header.startswith(b"PK"):
        if ext == ".docx":
            return (FormatType.DOCX, 1.0)
        elif ext == ".pptx":
            return (FormatType.PPTX, 1.0)
        elif ext == ".xlsx":
            return (FormatType.XLSX, 1.0)
        elif ext == ".epub":
            return (FormatType.EPUB, 1.0)
        zip_fmt = _disambiguate_zip_format(path)
        if zip_fmt in _ZIP_FORMAT_TO_TYPE:
            return (_ZIP_FORMAT_TO_TYPE[zip_fmt], 0.9)
        return (FormatType.UNKNOWN, 0.0)

    if header.startswith(b"%PDF"):
        return (FormatType.PDF, 1.0)

    # 2026-06-18 round 14 #4: the .ipynb entry must be checked before the
    # JSON magic-byte branch below. An .ipynb file IS valid JSON (a notebook
    # is a JSON array of cells), so "first byte is { or [" would otherwise
    # misclassify it as JSON. The IPYNBExtractor produces proper cells/code.
    if ext in EXTENSION_FORMATS:
        return EXTENSION_FORMATS[ext]

    # JSON detection: UTF-8 BOM or first char { or [ (no extension case)
    if header.startswith(b"\xef\xbb\xbf"):
        # UTF-8 BOM present at start, check first actual char
        try:
            with open(path, "rb") as f:
                # Skip BOM (3 bytes) and read first char after
                f.read(3)
                first_byte = f.read(1)
                if first_byte in (b"{", b"["):
                    return (FormatType.JSON, 1.0)
        except Exception as e:
            logger.warning(f"JSON detection failed: {e}")
    else:
        # No BOM, check if first byte is { or [
        if header[0:1] in (b"{", b"["):
            return (FormatType.JSON, 1.0)

    # XML detection: starts with <?xml (case-insensitive, no extension case)
    if header.startswith(b"<?xml") or header.startswith(b"<?XML") or header.startswith(b"<?Xml") or header.startswith(b"<?xMl"):
        return (FormatType.XML, 1.0)

    # HTML detection: check for <!DOCTYPE html> or <html> tag start
    try:
        with open(path, "rb") as f:
            content_start = f.read(1024).lower()
            if b"<!doctype html" in content_start or b"<html" in content_start:
                ext = path.suffix.lower()
                if ext in (".html", ".htm"):
                    return (FormatType.HTML, 1.0)
                return (FormatType.HTML, 0.9)
    except Exception as e:
        logger.warning(f"HTML detection failed: {e}")

    # Extension-based HTML fallback
    if ext in HTML_EXTENSIONS:
        return (FormatType.HTML, 0.5)

    # Image format detection
    if ext in IMAGE_EXTENSIONS:
        return (FormatType.IMAGE, 1.0)

    # WAV audio detection: RIFF header + WAVE form type at bytes 8-11
    try:
        with open(path, "rb") as f:
            header = f.read(12)
            if header.startswith(b"RIFF") and header[8:12] == b"WAVE":
                return (FormatType.AUDIO, 1.0)
    except Exception as e:
        logger.warning(f"AUDIO detection failed: {e}")

    # MP3 audio detection: ID3 prefix (ID3v2) or bytes 0-2 match ID3v2 pattern
    try:
        with open(path, "rb") as f:
            header = f.read(3)
            if header.startswith(b"ID3") or (len(header) >= 2 and header[0] in (0xFF,) and header[1] in (0xE0, 0xE1, 0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xEB, 0xEC, 0xED, 0xEE, 0xEF, 0xF0, 0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8, 0xF9, 0xFA, 0xFB, 0xFC, 0xFD, 0xFE, 0xFF)):
                ext = path.suffix.lower()
                if ext in (".mp3", ".mp2", ".mp1"):
                    return (FormatType.AUDIO, 1.0)
                return (FormatType.AUDIO, 0.8)
    except Exception as e:
        logger.warning(f"MP3 detection failed: {e}")

    # MP4 video detection: ftyp box at start (bytes 4-7 = "ftyp")
    try:
        with open(path, "rb") as f:
            header = f.read(12)
            if header[4:8] == b"ftyp":
                return (FormatType.VIDEO, 1.0)
    except Exception as e:
        logger.warning(f"VIDEO detection failed: {e}")

    # IPYNB detection: extension + JSON structure with ipynb nbformat mimetype
    if ext == ".ipynb":
        try:
            with open(path, "rb") as f:
                content = f.read()
                if b'"nbformat"' in content and b'"ipynb"' in content:
                    return (FormatType.IPYNB, 1.0)
                # Fallback: valid JSON with cells key
                if b'"cells"' in content:
                    return (FormatType.IPYNB, 0.9)
        except Exception as e:
            logger.warning(f"IPYNB detection failed: {e}")
        return (FormatType.IPYNB, 0.5)

    # YouTube .url file detection
    if ext == ".url":
        try:
            with open(path, encoding="utf-8") as f:
                first_line = f.readline().strip()
            if first_line.startswith("URL=") and _is_youtube_url(first_line[4:]):
                return (FormatType.YOUTUBE, 1.0)
        except (OSError, UnicodeDecodeError):
            pass

    # YouTube URL detection
    youtube_pattern = re.compile(
        r"(https?://)?(www\.)?(youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)[\w-]+"
    )
    if youtube_pattern.match(str(path)):
        return (FormatType.YOUTUBE, 1.0)

    return (FormatType.UNKNOWN, 0.0)
