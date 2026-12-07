"""Detection ↔ extraction format contract (issue #174).

Root-cause guard: the detector must never promise an extraction that the
pipeline cannot deliver. Every extension the detector maps to a concrete
``FormatType`` must either

* be listed in that extractor's ``supported_extensions()``, or
* be explicitly rejected via ``detector.UNSUPPORTED_EXTENSIONS`` with an
  actionable hint surfaced by the pipeline.

Every ``FormatType`` (except ``UNKNOWN``) must have an extractor in
``OPPPipeline.extractors`` unless it is deliberately whitelisted as
unsupported (``UNSUPPORTED_FORMAT_TYPES``).
"""

from pathlib import Path
import zipfile

import pytest

from opp import detector
from opp.detector import FormatType, detect_format
from opp.pipeline import OPPPipeline


# FormatTypes that intentionally have no extractor. Keep this list tiny and
# justified; it exists so the enum can carry a format before OPP supports it.
UNSUPPORTED_FORMAT_TYPES: set[FormatType] = {FormatType.ODT}

# Extensions the issue explicitly pins. Used by the behaviour tests below.
UNSUPPORTED_EXTENSION_CASES = [
    (".doc", "docx"),
    (".docm", "docx"),
    (".potx", "pptx"),
    (".pptm", "pptx"),
    (".odt", "docx"),
]


def _pipeline(tmp_path: Path) -> OPPPipeline:
    return OPPPipeline(tmp_path / "resources")


def _write_zip(path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


def test_every_format_type_has_extractor_or_is_explicitly_unsupported(tmp_path: Path):
    """No FormatType may exist without either an extractor or a whitelist entry."""
    pipeline = _pipeline(tmp_path)
    missing = [
        fmt.name
        for fmt in FormatType
        if fmt not in (FormatType.UNKNOWN,)
        and fmt not in UNSUPPORTED_FORMAT_TYPES
        and fmt not in pipeline.extractors
    ]
    assert not missing, (
        "detector FormatType(s) have no extractor and are not whitelisted as "
        f"unsupported: {missing}; pipeline.extractors={sorted(f.name for f in pipeline.extractors)}"
    )


def _declared_extension_formats() -> dict[str, FormatType]:
    """All suffix→FormatType routes declared by the detector."""
    extension_formats = getattr(detector, "EXTENSION_FORMATS", None)
    assert extension_formats, (
        "detector.EXTENSION_FORMATS is missing or empty; the extension→FormatType "
        "map must be the single source of truth for the contract test"
    )
    mapping = {ext: fmt for ext, (fmt, _confidence) in extension_formats.items()}
    for ext in detector.EMAIL_EXTENSIONS:
        mapping[ext] = FormatType.EMAIL
    for ext in detector.HTML_EXTENSIONS:
        mapping[ext] = FormatType.HTML
    for ext in detector.IMAGE_EXTENSIONS:
        mapping[ext] = FormatType.IMAGE
    return mapping


def test_whitelisted_format_types_have_no_detector_route():
    """A FormatType whitelisted as unsupported must have NO detection route.

    Second half of the root contract: whitelisting ODT at the enum level is
    only sound if the detector can never actually *emit* it. Otherwise adding
    ``"odt"`` back to a routing table would silently recreate the exact
    "detected → no extractor" break (issue #174). Pinned against both route
    tables: ``_ZIP_FORMAT_TO_TYPE`` (zip sniffing) and ``EXTENSION_FORMATS``
    (suffix fallback).
    """
    routes: set[FormatType] = set(detector._ZIP_FORMAT_TO_TYPE.values())
    routes |= {fmt for fmt, _ in getattr(detector, "EXTENSION_FORMATS", {}).values()}

    leaked = UNSUPPORTED_FORMAT_TYPES & routes
    assert not leaked, (
        f"FormatType(s) whitelisted as unsupported are still emitted by the "
        f"detector: {sorted(f.name for f in leaked)}; remove the route or the whitelist entry"
    )


def test_extension_map_exists_and_is_extractable(tmp_path: Path):
    """Every extension the detector maps to a FormatType must be extractable."""
    extension_formats = _declared_extension_formats()

    pipeline = _pipeline(tmp_path)
    failures: list[str] = []
    for ext, fmt in extension_formats.items():
        if fmt in UNSUPPORTED_FORMAT_TYPES:
            continue
        extractor = pipeline.extractors.get(fmt)
        if extractor is None:
            failures.append(f"{ext}: no extractor for {fmt.name}")
            continue
        if ext not in extractor.supported_extensions():
            failures.append(
                f"{ext}: detected as {fmt.name} but "
                f"{type(extractor).__name__}.supported_extensions()="
                f"{extractor.supported_extensions()}"
            )
    assert not failures, "detected-but-not-extractable extension(s): " + "; ".join(failures)


def test_unsupported_extensions_are_rejected_with_actionable_hint(tmp_path: Path):
    """The explicit rejection list is non-empty and its hints reach the caller."""
    unsupported = getattr(detector, "UNSUPPORTED_EXTENSIONS", None)
    assert unsupported, "detector.UNSUPPORTED_EXTENSIONS is missing or empty"

    pipeline = _pipeline(tmp_path)
    for ext, hint in unsupported.items():
        path = tmp_path / f"sample{ext}"
        path.write_bytes(b"PK\x03\x04placeholder")
        assert detect_format(path)[0] == FormatType.UNKNOWN, (
            f"{ext} must not be detected as a concrete format"
        )
        result = pipeline.process_file(path)
        assert result.errors, f"{ext} must produce an explicit error, got {result.errors}"
        message = " ".join(result.errors)
        assert hint in message, f"{ext} error must contain actionable hint {hint!r}, got {message!r}"
        assert "No extractor available" not in message


@pytest.mark.parametrize("ext,target", UNSUPPORTED_EXTENSION_CASES)
def test_unsupported_extension_behaviour(tmp_path: Path, ext: str, target: str):
    """Each rejected extension yields UNKNOWN + an actionable "save as" message."""
    path = tmp_path / f"sample{ext}"
    if ext in (".docm", ".potx", ".pptm"):
        # Simulate a real OOXML container so the ZIP sniffing path is exercised.
        _write_zip(path, {"[Content_Types].xml": b"<Types/>", "ppt/presentation.xml": b"<p/>"})
    elif ext == ".odt":
        _write_zip(path, {"META-INF/container.xml": b"<x/>", "content.xml": b"<x/>"})
    else:
        path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1legacy doc")

    fmt, confidence = detect_format(path)
    assert fmt == FormatType.UNKNOWN
    assert confidence == 0.0

    result = _pipeline(tmp_path).process_file(path)
    assert result.errors, f"{ext}: expected explicit error, got warnings={result.warnings}"
    message = " ".join(result.errors)
    assert "另存为" in message
    assert target in message
    assert "No extractor available" not in message


def test_tsv_is_detected_as_csv_and_extracted(tmp_path: Path):
    """.tsv is declared by CSVExtractor, so the detector must route it to CSV."""
    path = tmp_path / "table.tsv"
    path.write_text("name\tvalue\nalpha\t1\nbeta\t2\n", encoding="utf-8")

    fmt, confidence = detect_format(path)
    assert fmt == FormatType.CSV
    assert confidence == 1.0

    pipeline = _pipeline(tmp_path)
    assert ".tsv" in pipeline.extractors[FormatType.CSV].supported_extensions()

    result = pipeline.process_file(path)
    assert not result.errors, result.errors
    assert result.format_type == FormatType.CSV
    assert result.extraction_result is not None
    assert result.extraction_result.tables
    assert result.extraction_result.tables[0].headers == ["name", "value"]
    assert result.extraction_result.tables[0].rows == [["alpha", "1"], ["beta", "2"]]
