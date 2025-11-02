from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List
from datetime import datetime


@dataclass(frozen=True)
class BundleHint:
    """
    Minimal info that represents a monthly filings bundle we want to process.
    The real implementation will also carry discovered URLs/sizes.
    """
    year: int
    month: int
    label: str  # "YYYY-MM"
    source_url: str | None = None  # to be filled when we wire TEOS discovery


def canonize_months(year: int, months: Iterable[int]) -> List[BundleHint]:
    """
    Validate and normalize months. Future: verify availability via TEOS index.
    """
    hints: List[BundleHint] = []
    for m in months:
        if m < 1 or m > 12:
            raise ValueError(f"Invalid month: {m}")
        label = f"{year:04d}-{m:02d}"
        # placeholder source_url; we will populate once we implement TEOS listing
        hints.append(BundleHint(year=year, month=m, label=label, source_url=None))
    return hints


def default_recent_months(window: int = 1) -> List[BundleHint]:
    """
    Convenience: last N calendar months (UTC).
    """
    now = datetime.utcnow()
    y, m = now.year, now.month
    out: List[BundleHint] = []
    for i in range(window):
        mm = m - i
        yy = y
        while mm <= 0:
            mm += 12
            yy -= 1
        out.append(BundleHint(year=yy, month=mm, label=f"{yy:04d}-{mm:02d}"))
    return out
