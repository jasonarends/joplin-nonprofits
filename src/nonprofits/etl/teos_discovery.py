from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List
from urllib.parse import urljoin
import re

import httpx
from lxml import html


TEOS_INDEX_ROOT = "https://www.irs.gov/charities-non-profits/"


@dataclass(frozen=True)
class BundleHint:
    year: int
    month: int
    label: str        # "YYYY-MM"
    source_url: str   # absolute URL to the monthly XML ZIP


def _year_page_url(year: int) -> str:
    # TEOS pages are "form-990-series-downloads-YYYY" for specific years.
    # Example: https://www.irs.gov/charities-non-profits/form-990-series-downloads-2023
    if year >= 2017:  # TEOS bulk covers 2017+ :contentReference[oaicite:1]{index=1}
        return urljoin(TEOS_INDEX_ROOT, f"form-990-series-downloads-{year}")
    # Fallback to generic page listing and let parse fail loudly
    return urljoin(TEOS_INDEX_ROOT, "form-990-series-downloads")


def discover_monthly_xml_bundles(year: int) -> List[BundleHint]:
    """
    Scrape the TEOS 'Form 990 series downloads – YEAR' page and extract monthly XML ZIP links.

    The page lists monthly ZIPs; some months may be split (multiple ZIPs).
    We currently take the first XML ZIP per month. We will extend to handle multiples later. :contentReference[oaicite:2]{index=2}
    """
    url = _year_page_url(year)
    with httpx.Client(timeout=30) as client:
        r = client.get(url)
        r.raise_for_status()
        doc = html.fromstring(r.text)

    # Links are typically <a href="...zip"> with text containing "XML"
    # We also pull the month number from link text or neighbor text.
    links: List[BundleHint] = []
    for a in doc.xpath("//a[contains(@href,'.zip')]"):
        href: str = a.get("href") or ""
        text = " ".join(a.text_content().split())
        if "XML" not in text.upper():
            continue

        abs_url = href if href.startswith("http") else urljoin(url, href)

        # Try to infer YYYY-MM from link text; fallback to guessing from URL.
        # Common patterns: "January XML", "2025 Jan XML", etc.
        mm = _extract_month_number(text) or _extract_month_number(abs_url)
        yy = _extract_year_number(text) or _extract_year_number(abs_url) or year
        if mm is None or yy != year:
            continue

        label = f"{yy:04d}-{mm:02d}"
        # Only keep the first XML per month for now.
        if any(b.label == label for b in links):
            continue

        links.append(BundleHint(year=yy, month=mm, label=label, source_url=abs_url))

    # Sort by month
    links.sort(key=lambda b: b.month)
    return links


_MONTHS = {
    "JANUARY": 1, "FEBRUARY": 2, "MARCH": 3, "APRIL": 4, "MAY": 5, "JUNE": 6,
    "JULY": 7, "AUGUST": 8, "SEPTEMBER": 9, "OCTOBER": 10, "NOVEMBER": 11, "DECEMBER": 12,
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "JUN": 6, "JUL": 7, "AUG": 8, "SEP": 9, "SEPT": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def _extract_month_number(s: str | None) -> int | None:
    if not s:
        return None
    u = s.upper()
    # Try alpha month names
    for name, num in _MONTHS.items():
        if re.search(rf"\b{name}\b", u):
            return num
    # Try numeric -MM- or _MM_
    m = re.search(r"[^0-9](1[0-2]|0?[1-9)(])[^0-9]", u)
    if m:
        val = int(re.sub(r"[^\d]", "", m.group(0)))
        if 1 <= val <= 12:
            return val
    return None


def _extract_year_number(s: str | None) -> int | None:
    if not s:
        return None
    m = re.search(r"\b(20[0-9]{2})\b", s)
    return int(m.group(1)) if m else None
