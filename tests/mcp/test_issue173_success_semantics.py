"""Issue #173 — MCP ``success`` must reflect extraction failure.

Before #173 the serializer unconditionally returned ``success: true`` and put
the real failure only in ``errors[]``. Agents keyed off ``success`` therefore
treated a broken document as a successful extraction, and ``batch_extract``
counted it in ``successful`` as well.

These are integration-level regressions through the public MCP tools:
``extract_document`` (single file) and ``batch_extract`` (counts).
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from opp.mcp import server as opp_server
from opp.mcp.config import MCPConfig

PHASE0_OFFICE_DIR = (
    Path(__file__).parent.parent.parent / "batch_test" / "phase0_office"
).resolve()
DOCX_PATH = str(PHASE0_OFFICE_DIR / "normal.docx")


@pytest.fixture
def setup_server(tmp_path: Path):
    cfg = MCPConfig(
        allowed_directories=[PHASE0_OFFICE_DIR, tmp_path.resolve()],
        max_file_size_bytes=100_000_000,
        request_timeout_seconds=60,
        max_images_per_extraction=100,
        max_extraction_depth=3,
        resource_storage_dir=tmp_path / "resources",
    )
    opp_server._init_server(cfg)
    return cfg


def _broken_docx(tmp_path: Path) -> Path:
    """A zip that the detector reports as DOCX but that cannot be opened."""
    path = tmp_path / "broken.docx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("x.txt", "not a docx")
    return path


def _unsupported_odt(tmp_path: Path) -> Path:
    """A valid ODT container: detected as ODT, but OPP has no extractor."""
    path = tmp_path / "unsupported.odt"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("content.xml", "<office:document-content/>")
    return path


def _unknown_file(tmp_path: Path) -> Path:
    """Allowed extension, but the bytes match no detector signature."""
    path = tmp_path / "mystery.txt"
    path.write_bytes(b"\x01\x02\x03 not a recognized document format")
    return path


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "builder",
    [_broken_docx, _unsupported_odt],
    ids=["broken-docx", "unsupported-format"],
)
async def test_extract_document_does_not_report_failure_as_success(
    setup_server, tmp_path: Path, builder
):
    """A real extraction failure must come back as ``success: false``."""
    source = builder(tmp_path)

    result = await opp_server.extract_document(str(source), output_formats=["md"])

    assert result["success"] is False, (
        f"{source.name} could not be extracted but MCP reported success: {result!r}"
    )


@pytest.mark.asyncio
async def test_unknown_format_reports_success_with_warnings(setup_server, tmp_path: Path):
    """UNKNOWN carries no errors, so ``success`` stays true like the CLI.

    The CLI exits 0 and prints a warning for an undetectable format; MCP must
    not be stricter than the CLI. See #175.
    """
    source = _unknown_file(tmp_path)

    result = await opp_server.extract_document(str(source), output_formats=["md"])

    assert result["success"] is True  # 与 CLI 一致；见 #175
    assert result["content"]["warnings"], (
        "the UNKNOWN warning must stay readable in warnings[]"
    )


@pytest.mark.asyncio
async def test_broken_docx_keeps_errors_for_diagnostics(setup_server, tmp_path: Path):
    """The failure flag must not replace the reason carried by ``errors``."""
    source = _broken_docx(tmp_path)

    result = await opp_server.extract_document(str(source), output_formats=["md"])

    assert result["success"] is False
    assert result["errors"], "the extraction error must stay readable in errors[]"


@pytest.mark.asyncio
async def test_batch_extract_counts_only_successful_entries(setup_server, tmp_path: Path):
    """``successful``/``failed`` must follow per-entry ``success``."""
    good = DOCX_PATH
    broken = str(_broken_docx(tmp_path))
    unsupported = str(_unsupported_odt(tmp_path))
    unknown = str(_unknown_file(tmp_path))

    result = await opp_server.batch_extract(
        [good, broken, unsupported, unknown], output_formats=["md"]
    )

    body = result["content"]
    # UNKNOWN has no errors and matches CLI exit 0 + warning, so it counts as
    # successful here; see #175.
    assert body["successful"] == 2
    assert body["failed"] == 2

    entries = {entry["file_path"]: entry for entry in body["results"]}
    assert entries[good]["success"] is True
    assert entries[broken]["success"] is False
    assert entries[unsupported]["success"] is False
    assert entries[unknown]["success"] is True
    assert entries[unknown]["warnings"]
    assert entries[broken]["errors"]
