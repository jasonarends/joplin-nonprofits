from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from nonprofits.etl.parse.headers import Header990, parse_header
from nonprofits.etl.parse.details import FilingDetails, parse_details


@dataclass
class ParsedFiling:
    header: Header990
    details: FilingDetails
    xml_path: Path
    bundle_label: Optional[str]
    xml_sha256: str


def parse_filing_from_bytes(
    xml_bytes: bytes,
    *,
    xml_path: Path,
    bundle_label: Optional[str] = None,
) -> Optional[ParsedFiling]:
    header = parse_header(xml_bytes)
    if not header:
        return None

    details = parse_details(xml_bytes, header)
    if not details:
        return None

    sha = hashlib.sha256(xml_bytes).hexdigest()
    return ParsedFiling(
        header=header,
        details=details,
        xml_path=xml_path,
        bundle_label=bundle_label,
        xml_sha256=sha,
    )


def parse_filing(
    xml_path: Path,
    *,
    bundle_label: Optional[str] = None,
) -> Optional[ParsedFiling]:
    try:
        xml_bytes = xml_path.read_bytes()
    except Exception:
        return None
    return parse_filing_from_bytes(
        xml_bytes,
        xml_path=xml_path,
        bundle_label=bundle_label,
    )
