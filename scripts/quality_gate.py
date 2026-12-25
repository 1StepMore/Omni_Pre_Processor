#!/usr/bin/env python3
"""Deterministic L2 quality gate for OPP extraction outputs.

Checks extracted XLIFF (.xlf/.xliff) or plain-text views (.txt/.md) for
obvious defects. No network, no LLM.

Usage:
    python3 scripts/quality_gate.py <path> [<path> ...] [--json]

Exit codes:
    0  clean (no defects)
    1  defects found
    2  usage / file not readable
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

LEAK_MARKERS = [
    "Traceback (most recent call last)",
    "TODO",
    "待补充",
    "{{",
    "{%",
    "\ufffd",
]

TEXT_SUFFIXES = {".txt", ".md"}
XLIFF_SUFFIXES = {".xlf", ".xliff"}
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | XLIFF_SUFFIXES


def _local(tag: str) -> str:
    """Return the local name of an XML tag, stripping any namespace."""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _iter_by_local(root: ET.Element, name: str):
    """Yield descendants (including root) whose local tag name matches."""
    for elem in root.iter():
        if _local(elem.tag) == name:
            yield elem


def _text_content(elem: ET.Element) -> str:
    """Return the concatenated text content of an element."""
    return "".join(elem.itertext())


def check_text(path: str, text: str) -> list[str]:
    """General checks that apply to any supported input."""
    defects: list[str] = []
    if not text.strip():
        defects.append(f"{path}: empty file (no content after strip)")
    for marker in LEAK_MARKERS:
        if marker in text:
            defects.append(f"{path}: contains forbidden marker {marker!r}")
    for i, ch in enumerate(text):
        if ch in ("\n", "\t", "\r"):
            continue
        if ord(ch) < 0x20 or ord(ch) == 0x7F:
            line = text.count("\n", 0, i) + 1
            defects.append(
                f"{path}: contains control character U+{ord(ch):04X} at line {line}"
            )
            break
    return defects


def check_xliff(path: str, text: str) -> list[str]:
    """XLIFF-specific structural checks."""
    defects: list[str] = []
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        defects.append(f"{path}: invalid XML ({exc})")
        return defects

    units = list(_iter_by_local(root, "trans-unit"))
    if not units:
        defects.append(f"{path}: no <trans-unit> elements found")
        return defects

    seen_ids: dict[str, int] = {}
    for idx, unit in enumerate(units):
        unit_id = unit.get("id")
        label = f"id={unit_id!r}" if unit_id is not None else f"index={idx}"

        # id uniqueness
        if unit_id is not None:
            if unit_id in seen_ids:
                defects.append(
                    f"{path}: duplicate <trans-unit> id {unit_id!r} "
                    f"(first at index {seen_ids[unit_id]}, again at index {idx})"
                )
            else:
                seen_ids[unit_id] = idx

        # source presence / non-empty
        sources = list(_iter_by_local(unit, "source"))
        # Only direct-ish sources for this unit: but iter_by_local scans descendants,
        # which is fine for trans-unit (source is a child). Avoid picking up nested units' sources.
        # trans-unit should not contain trans-unit, so this is safe.
        if not sources:
            defects.append(f"{path}: <trans-unit> {label} missing <source>")
        else:
            # check the first/each source belonging to this unit
            for src in sources:
                if not _text_content(src).strip():
                    defects.append(
                        f"{path}: <trans-unit> {label} has empty <source>"
                    )
                    break

        # inline tag balance: <bx> count == <ex> count (if they exist)
        bx_count = sum(1 for _ in _iter_by_local(unit, "bx"))
        ex_count = sum(1 for _ in _iter_by_local(unit, "ex"))
        if (bx_count > 0 or ex_count > 0) and bx_count != ex_count:
            defects.append(
                f"{path}: <trans-unit> {label} has unbalanced inline tags "
                f"(bx={bx_count}, ex={ex_count})"
            )

    return defects


def check_file(path: Path) -> list[str]:
    """Run all applicable checks for a single file. Raises OSError on read failure."""
    text = path.read_text(encoding="utf-8", errors="replace")
    defects = check_text(str(path), text)
    if path.suffix.lower() in XLIFF_SUFFIXES:
        defects.extend(check_xliff(str(path), text))
    return defects


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="quality_gate.py",
        description="Deterministic L2 quality gate for OPP extraction outputs.",
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="Files to check (.xlf/.xliff or .txt/.md)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit JSON report to stdout",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv if argv is not None else sys.argv[1:])
    except SystemExit as exc:
        # argparse uses exit code 2 for usage errors, which matches our contract.
        code = exc.code if isinstance(exc.code, int) else 2
        return code

    all_defects: list[str] = []
    files_checked = 0

    for raw in args.paths:
        path = Path(raw)
        if not path.exists():
            print(f"error: file not found: {path}", file=sys.stderr)
            return 2
        if not path.is_file():
            print(f"error: not a file: {path}", file=sys.stderr)
            return 2
        if path.suffix.lower() not in SUPPORTED_SUFFIXES:
            print(
                f"error: unsupported file type {path.suffix!r}: {path} "
                f"(supported: {', '.join(sorted(SUPPORTED_SUFFIXES))})",
                file=sys.stderr,
            )
            return 2
        try:
            defects = check_file(path)
        except OSError as exc:
            print(f"error: cannot read {path}: {exc}", file=sys.stderr)
            return 2

        files_checked += 1
        all_defects.extend(defects)

    report = {"defects": all_defects, "files": files_checked}

    if args.json_output:
        print(json.dumps(report, ensure_ascii=False))
    else:
        if all_defects:
            for defect in all_defects:
                print(defect)
        else:
            print(f"OK: {files_checked} file(s) clean")

    return 1 if all_defects else 0


if __name__ == "__main__":
    raise SystemExit(main())
