from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Iterable, Iterator, List, Optional


@dataclass
class PostcardRecord:
    ein: str
    tax_year: Optional[int]
    org_name: Optional[str]
    fy_start: Optional[str]
    fy_end: Optional[str]
    receipt_date: Optional[str]
    website_or_email: Optional[str]
    officer_name: Optional[str]
    address_city: Optional[str]
    address_state: Optional[str]
    address_zip: Optional[str]
    raw_columns: List[str]

    def as_json(self) -> str:
        return json.dumps({"cols": self.raw_columns}, ensure_ascii=False)


def _norm_zip(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    value = value.strip()
    if len(value) >= 5 and value[:5].isdigit():
        return value[:5]
    return value


def _to_int(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if value and value.strip() else None
    except Exception:
        return None


def parse_postcard_rows(lines: Iterable[str]) -> Iterator[PostcardRecord]:
    for line in lines:
        if not line:
            continue
        cols = line.rstrip("\n").split("|")
        padded = cols + [""] * (16 - len(cols)) if len(cols) < 16 else cols

        ein = (padded[0] or "").strip()
        if not ein:
            continue

        yield PostcardRecord(
            ein=ein,
            tax_year=_to_int(padded[1]),
            org_name=(padded[2] or "").strip() or None,
            fy_start=(padded[5] or "").strip() or None,
            fy_end=(padded[6] or "").strip() or None,
            receipt_date=(padded[4] or "").strip() or None,
            website_or_email=(padded[7] or "").strip() or None,
            officer_name=(padded[8] or "").strip() or None,
            address_city=(padded[11] or "").strip() or None,
            address_state=(padded[13] or "").strip() or None,
            address_zip=_norm_zip(padded[14] if len(padded) > 14 else None),
            raw_columns=cols,
        )
