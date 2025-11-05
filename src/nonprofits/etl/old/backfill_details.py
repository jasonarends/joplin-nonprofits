from __future__ import annotations

from pathlib import Path
from typing import Iterable, Tuple

from .load_returns import apply_return_details, region_allows
from .parse_990_header import parse_header
from .parse_990_details import parse_return_details, ParsedReturnDetails


def _iter_xml_files(root: Path) -> Iterable[Path]:
    if not root.exists():
        return []
    if root.is_file() and root.suffix.lower() == ".xml":
        return [root]
    return sorted(p for p in root.rglob("*.xml") if p.is_file())


def backfill_details_from_xml(root: Path, batch_size: int = 50, enforce_region: bool = True) -> Tuple[int, int, int]:
    """
    Parse saved XML files within `root` and apply detail enrichment.

    Returns:
        processed: XML files inspected
        kept: number of filings that passed region filters
        updated: rows updated in irs_990_return
    """
    processed = 0
    kept = 0
    updated = 0
    batch: list[ParsedReturnDetails] = []

    for xml_file in _iter_xml_files(root):
        processed += 1
        try:
            xml_bytes = xml_file.read_bytes()
        except Exception:
            continue

        header = parse_header(xml_bytes)
        if not header:
            continue

        if enforce_region and not region_allows(header):
            continue
        kept += 1

        details = parse_return_details(xml_bytes, header)
        if not details:
            continue
        batch.append(details)

        if len(batch) >= batch_size:
            updated += apply_return_details(batch)
            batch = []

    if batch:
        updated += apply_return_details(batch)

    return processed, kept, updated
