"""File extraction command — ``process_single_file``.

Extracted from ``cli.py`` during the Task 3.7 split. The function is
re-exported from ``opp.cli`` for backward compatibility with tests that
patch ``opp.cli.process_single_file``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

from opp.contracts import Manifest
from opp.detector import FormatType, detect_format
from opp.error_handler import ErrorHandler
from opp.logger import get_logger
from opp.pipeline import OPPPipeline, ProcessingResult
from opp.terms import write_terms_json
from opp.cliutils import (
    _compute_file_md5,
    _count_xliff_units,
    _detect_format_from_extension,
    get_opp_version,
)


def _manifest_format(path: Path) -> str:
    """Format label written into the manifest.

    Extension map first — it is the historical spelling every consumer already
    sees (``PDF``/``DOCX``/``EML``/``MSG``/``MARKDOWN``), so nothing changes for
    known extensions. Only when the map yields ``UNKNOWN`` do we consult the
    content detector, which is what the pipeline actually extracts with: an
    ``.ipynb`` used to be labelled ``UNKNOWN`` while ipynb was extracted
    (#165).
    """
    by_extension = _detect_format_from_extension(path)
    if by_extension != "UNKNOWN":
        return by_extension
    detected, _confidence = detect_format(path)
    return detected.value.upper()


def _record_file_result(stats: dict, record: dict) -> None:
    """Append a per-file result record to ``stats["results"]`` (T-04).

    ``record`` carries ``file``, ``success``, ``outputs`` (absolute paths)
    and ``warnings`` so the CLI can emit one machine-readable JSON object.
    """
    stats.setdefault("results", []).append(record)


def _align_skeleton_with_xliff_ids(skeleton_path: Path, xliff_path: Path) -> None:
    """Post-process the skeleton ZIP to align data-trans-unit-id with XLIFF ids.

    The OPP XLIFF generator iterates `extraction_result.paragraphs` and assigns
    `id=str(idx+1)`. The EPUB skeleton builder iterates spine chapters' DOM order.
    These two iterators are different, so the IDs in the skeleton and XLIFF
    don't match by default. After both are written, parse the XLIFF to build
    a text→id map, then update the skeleton's `data-trans-unit-id` attributes
    in each XHTML by matching the element's text to the XLIFF source.

    This enables ORF's `_apply_segments_to_xhtml()` to find matches by id.
    """
    if not skeleton_path.exists() or not xliff_path.exists():
        return
    try:
        from lxml import etree
        from bs4 import BeautifulSoup
        import zipfile

        # Parse XLIFF to build text -> trans-unit-id map
        ns = {"x": "urn:oasis:names:tc:xliff:document:1.2"}
        tree = etree.parse(str(xliff_path))
        text_to_id: dict[str, str] = {}
        for tu in tree.xpath("//x:trans-unit", namespaces=ns):
            source = tu.findtext("x:source", "", namespaces=ns)
            tu_id = tu.get("id", "")
            if source and tu_id:
                text_to_id[source.strip()] = tu_id
        if not text_to_id:
            return

        # Read the skeleton ZIP
        with zipfile.ZipFile(skeleton_path, "r") as z_in:
            contents = {name: z_in.read(name) for name in z_in.namelist()}

        # Update XHTML entries
        updated = False
        for name in list(contents.keys()):
            if not (name.endswith(".xhtml") or name.endswith(".html") or name.endswith(".htm")):
                continue
            data = contents[name]
            if b"data-trans-unit-id" not in data:
                continue
            soup = BeautifulSoup(data.decode("utf-8"), "html.parser")
            file_changed = False
            for element in soup.find_all(attrs={"data-trans-unit-id": True}):
                text = element.get_text(strip=True)
                if text in text_to_id:
                    element["data-trans-unit-id"] = text_to_id[text]
                    file_changed = True
            if file_changed:
                contents[name] = str(soup).encode("utf-8")
                updated = True

        # Write the updated skeleton ZIP
        if updated:
            with zipfile.ZipFile(skeleton_path, "w", zipfile.ZIP_DEFLATED) as z_out:
                for name, data in contents.items():
                    z_out.writestr(name, data)
    except Exception as e:
        # Non-fatal: log and continue
        get_logger().debug(f"Failed to align skeleton IDs with XLIFF: {e}")


def process_single_file(
    file_path: Path,
    args: argparse.Namespace,
    pipeline: OPPPipeline,
    stats: dict,
    _error_handler: ErrorHandler,
) -> bool:
    """Extract a single document file through the OPP pipeline.

    Parameters
    ----------
    file_path:
        Path to the input document.
    args:
        Parsed CLI arguments (argparse.Namespace).
    pipeline:
        Initialised OPPPipeline instance.
    stats:
        Mutable dict tracking ``files_processed`` / ``errors`` counters.
    _error_handler:
        ErrorHandler instance (currently unused by the function body but
        kept in the signature for backward compatibility).

    Returns
    -------
    bool
        ``True`` on success, ``False`` on failure.
    """
    try:
        record: dict = {
            "file": str(file_path),
            "success": False,
            "outputs": {},
            "warnings": [],
        }
        outputs: dict[str, str] = {}
        if getattr(args, "log_format", None):
            os.environ["OMNI_LOG_FORMAT"] = args.log_format

        if args.ocr_engine:
            os.environ["OPP_OCR_ENGINE"] = args.ocr_engine
        if args.ocr_lang:
            os.environ["OPP_OCR_LANG"] = args.ocr_lang

        if args.asr_engine:
            os.environ["OPP_ASR_ENGINE"] = args.asr_engine
        if args.model_size:
            os.environ["OPP_MODEL_SIZE"] = args.model_size

        # PDF + html/both: use PDF2HTMLExtractor directly (before process_file)
        if args.target_format in ("html", "both") and file_path.suffix.lower() == ".pdf":
            from opp.extractors.pdf2html import PDF2HTMLExtractor
            try:
                pdf2html = PDF2HTMLExtractor()
                extraction_result = pdf2html.extract(file_path)
                proc_result = ProcessingResult(
                    content=extraction_result.content,
                    format_type=FormatType.HTML,
                    images_stored=0,
                    extraction_result=extraction_result,
                )
            except Exception as e:
                stats["errors"] += 1
                record["error"] = str(e)
                _record_file_result(stats, record)
                get_logger().error(f"PDF2HTML extraction failed for {file_path}: {e}")
                return False
        else:
            proc_result = pipeline.process_file(file_path)
        # 2026-06-18 round 16 Phase B2: end-to-end request_id.
        request_id = str(uuid.uuid4())

        if proc_result.errors:
            stats["errors"] += 1
            record["error"] = "; ".join(str(e) for e in proc_result.errors)
            _record_file_result(stats, record)
            for error in proc_result.errors:
                get_logger().error(f"{file_path}: {error}")
            return False

        if proc_result.extraction_result is None:
            stats["errors"] += 1
            record["error"] = "No extraction result"
            _record_file_result(stats, record)
            get_logger().error(f"No extraction result for {file_path}")
            return False

        # Issue #191: -o (single file, single content artifact) redirects the
        # main output file; auxiliary artifacts keep the same base name in the
        # same directory. Multi-file/batch runs never set content_output.
        output_override = getattr(args, "content_output", None)
        if output_override is not None:
            output_override = Path(output_override)
            output_dir = output_override.parent
            base_name = output_override.stem
        else:
            output_dir = args.output_dir if args.output_dir else file_path.parent
            base_name = file_path.stem
        output_dir.mkdir(parents=True, exist_ok=True)

        md_path = output_dir / f"{base_name}.md"
        xliff_path = output_dir / f"{base_name}.xlf"
        html_out_path = output_dir / f"{base_name}.html"
        if output_override is not None:
            if args.target_format == "md":
                md_path = output_override
            elif args.target_format == "xlf":
                xliff_path = output_override
            elif args.target_format == "html":
                html_out_path = output_override

        style_mapping = json.loads(args.style_map) if args.style_map else None

        if args.target_format in ("md", "both"):
            pipeline.generate_markdown(
                proc_result.extraction_result, md_path, proc_result.attachment_results,
                style_mapping=style_mapping, embed_images=not args.no_embed_images,
            )
            outputs["md"] = str(md_path.resolve())
            get_logger().info(f"Generated: {md_path}")

        if args.target_format in ("xlf", "both"):
            pipeline.generate_xliff(
                proc_result.extraction_result,
                xliff_path,
                args.source_lang,
                args.target_lang,
                request_id=request_id,
            )
            outputs["xliff"] = str(xliff_path.resolve())
            get_logger().info(f"Generated: {xliff_path}")

        if args.target_format in ("html", "both"):
            if proc_result.extraction_result and proc_result.extraction_result.skeleton_html:
                html_out_path.write_text(
                    proc_result.extraction_result.skeleton_html, encoding="utf-8"
                )
                outputs["html"] = str(html_out_path.resolve())
                get_logger().info(f"Generated: {html_out_path}")
            else:
                get_logger().warning(f"No HTML skeleton available for {file_path}")

        # Always emit images.json when images are present (POST_MORTEM OPP-1).
        # Issue #139: also emit it when the separate-images step wrote files
        # to {base}_images/ — even if the extraction result carries no image
        # entries, the manifest writer rebuilds the entries from the markdown
        # references instead of leaving OL/ORF to conclude "no images".
        images_json_path: Path | None = None
        images_dir = output_dir / f"{base_name}_images"
        has_orphan_image_files = images_dir.is_dir() and any(images_dir.iterdir())
        if proc_result.extraction_result is not None and (
            proc_result.extraction_result.images or has_orphan_image_files
        ):
            images_json_path = output_dir / f"{base_name}_images.json"
            pipeline.generate_images_json(
                proc_result.extraction_result, images_json_path
            )
            get_logger().info(f"Generated: {images_json_path}")
        if images_json_path is not None:
            outputs["images_json"] = str(images_json_path.resolve())

        # Emit terms.json when candidates are present (OPP#116 M3). OPP only
        # outputs structural candidates; semantic filtering stays with OL.
        # OPP_TERMS_JSON=0 disables the artifact (escape hatch, default on).
        terms_json_path: Path | None = None
        if (
            os.environ.get("OPP_TERMS_JSON", "1") != "0"
            and proc_result.extraction_result is not None
        ):
            terms_json_path = output_dir / f"{base_name}_terms.json"
            terms = write_terms_json(
                proc_result.extraction_result.paragraphs, terms_json_path
            )
            if terms is None:
                terms_json_path = None
            else:
                outputs["terms_json"] = str(terms_json_path.resolve())
                get_logger().info(f"Generated: {terms_json_path}")

        try:
            file_size = file_path.stat().st_size
            file_hash = _compute_file_md5(file_path)
        except OSError as e:
            stats["errors"] += 1
            record["error"] = str(e)
            _record_file_result(stats, record)
            get_logger().error(f"Cannot access file {file_path}: {e}")
            return False

        manifest = {
            "manifest_version": "1.0",
            "request_id": request_id,
            "generated_at": datetime.now().isoformat() + "Z",
            "tool": "OPP",
            "tool_version": get_opp_version(),
            "source": {
                "file_path": str(file_path.resolve()),
                "original_filename": file_path.name,
                "format": _manifest_format(file_path),
                "file_size_bytes": file_size,
                "file_hash_md5": file_hash,
            },
            "extraction": {
                "source_lang": args.source_lang or "zh",
                "target_lang": args.target_lang or "en",
                "outputs": {
                    "markdown": {
                        "path": str(md_path.relative_to(output_dir)) if md_path.exists() else None,
                        "paragraph_count": len(proc_result.extraction_result.paragraphs) if proc_result.extraction_result else 0,
                        "table_count": len(proc_result.extraction_result.tables) if proc_result.extraction_result else 0,
                    },
                    "xliff": {
                        "path": str(xliff_path.relative_to(output_dir)) if xliff_path.exists() else None,
                        "trans_unit_count": _count_xliff_units(xliff_path) if xliff_path.exists() else 0,
                    },
                    "images_json": {
                        "path": str(images_json_path.relative_to(output_dir)) if images_json_path and images_json_path.exists() else None,
                    } if images_json_path is not None else None,
                },
                "images": [
                    {
                        "mime_type": img.mime_type,
                        "width": img.width,
                        "height": img.height,
                        "data_size_bytes": len(img.data),
                    }
                    for img in (proc_result.extraction_result.images if proc_result.extraction_result else [])
                ],
                "warnings": proc_result.extraction_result.warnings if proc_result.extraction_result else [],
            },
            "resources": {
                "storage_dir": str(args.resource_dir.resolve()) if args.resource_dir else str(Path.cwd() / "resources"),
                "image_count": len(proc_result.extraction_result.images) if proc_result.extraction_result else 0,
            },
        }
        # Enforce the OPP -> OL/ORF manifest contract (contracts/manifest.py).
        Manifest.model_validate(manifest)

        manifest_path = output_dir / f"{base_name}_manifest.json"
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
        get_logger().info(f"Manifest written: {manifest_path}")

        # ========== Save skeleton.zip ==========
        skeleton_path = pipeline.save_skeleton(
            proc_result.extraction_result,
            base_name,
            output_dir
        )
        if skeleton_path:
            # Align skeleton data-trans-unit-id with XLIFF trans-unit ids.
            # OPP XLIFF generator and skeleton builder iterate the same paragraph
            # list in different orders, so the IDs in the skeleton don't match the
            # XLIFF's. Post-process by matching element text to XLIFF source.
            if (
                args.target_format in ("xlf", "both")
                and proc_result.format_type == FormatType.EPUB
                and xliff_path.exists()
            ):
                _align_skeleton_with_xliff_ids(skeleton_path, xliff_path)
            manifest["skeleton"] = {
                "path": str(skeleton_path.relative_to(output_dir)),
                "format": "ZIP",
                "key_files": proc_result.extraction_result.skeleton_files,
            }
            # Re-write manifest with skeleton info
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2, ensure_ascii=False)

        outputs["manifest"] = str(manifest_path.resolve())
        if skeleton_path:
            outputs["skeleton"] = str(skeleton_path.resolve())
        record["success"] = True
        record["outputs"] = outputs
        record["warnings"] = list(proc_result.extraction_result.warnings or [])
        _record_file_result(stats, record)

        return True

    except Exception as e:
        stats["errors"] += 1
        record["error"] = str(e)
        _record_file_result(stats, record)
        get_logger().exception(f"Error processing {file_path}: {e}")
        # Surface the failure reason on stderr (STANDARDS.md#exit-codes):
        # the log file is not visible to CLI callers.
        print(f"Error processing {file_path}: {e}", file=sys.stderr)
        return False
